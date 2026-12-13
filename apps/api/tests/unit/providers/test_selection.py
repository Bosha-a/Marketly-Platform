"""Unit tests for ModelRegistry.require_selection and no-fallback invariants (T011)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import pytest

from app.config import Settings
from app.errors import (
    MODEL_DISABLED,
    MODEL_PROVIDER_MISMATCH,
    MODEL_UNKNOWN,
    VALIDATION_FAILED,
    ApiError,
)
from app.providers.catalog import ModelRegistry, Selection, clear_registry_cache, get_registry
from app.schemas.credentials import Provider


def _build_fixture_registry(tmp_path: Path) -> ModelRegistry:
    toml_path = tmp_path / "models.toml"
    toml_path.write_text(
        """
[[models]]
id = "gemini-3.5-flash-lite"
provider = "gemini"
kind = "text"
display_name = "Gemini Text Enabled"
doc_url = "https://ai.google.dev/gemini-api/docs/models"
verified_at = 2026-12-01
enabled = true

[[models]]
id = "gemini-nano-banana-2.1"
provider = "gemini"
kind = "image"
display_name = "Gemini Image Enabled"
aspect_ratios = ["1:1", "4:5", "1.91:1"]
doc_url = "https://ai.google.dev/gemini-api/docs/image-generation"
verified_at = 2026-12-01
enabled = true

[[models]]
id = "gpt-6.2-sol"
provider = "openai"
kind = "text"
display_name = "OpenAI Text Enabled"
doc_url = "https://platform.openai.com/docs/models"
verified_at = 2026-12-01
enabled = true

[[models]]
id = "gpt-image-2.5-flare"
provider = "openai"
kind = "image"
display_name = "OpenAI Image Enabled"
aspect_ratios = ["1:1", "4:5", "1.91:1"]
doc_url = "https://platform.openai.com/docs/models"
verified_at = 2026-12-01
enabled = true

[[models]]
id = "gemini-disabled-text"
provider = "gemini"
kind = "text"
display_name = "Gemini Text Disabled"
enabled = false

[[models]]
id = "gemini-disabled-image"
provider = "gemini"
kind = "image"
display_name = "Gemini Image Disabled"
aspect_ratios = ["1:1"]
enabled = false
""".strip()
        + "\n",
        encoding="utf-8",
    )
    return ModelRegistry.load(toml_path, fake=False)


@pytest.mark.parametrize(
    ("provider", "text_model", "image_model", "output", "expected_code", "expected_fields"),
    [
        (
            Provider.GEMINI,
            "no-such-text",
            "gemini-nano-banana-2.1",
            "caption_and_image",
            MODEL_UNKNOWN,
            {"text_model": MODEL_UNKNOWN},
        ),
        (
            Provider.GEMINI,
            "gemini-3.5-flash-lite",
            "no-such-image",
            "caption_and_image",
            MODEL_UNKNOWN,
            {"image_model": MODEL_UNKNOWN},
        ),
        (
            Provider.GEMINI,
            "gemini-disabled-text",
            "gemini-nano-banana-2.1",
            "caption_and_image",
            MODEL_DISABLED,
            {"text_model": MODEL_DISABLED},
        ),
        (
            Provider.GEMINI,
            "gemini-3.5-flash-lite",
            "gemini-disabled-image",
            "caption_and_image",
            MODEL_DISABLED,
            {"image_model": MODEL_DISABLED},
        ),
        (
            Provider.GEMINI,
            "gpt-6.2-sol",
            "gemini-nano-banana-2.1",
            "caption_and_image",
            MODEL_PROVIDER_MISMATCH,
            {"text_model": MODEL_PROVIDER_MISMATCH},
        ),
        (
            Provider.GEMINI,
            "gemini-3.5-flash-lite",
            "gpt-image-2.5-flare",
            "caption_and_image",
            MODEL_PROVIDER_MISMATCH,
            {"image_model": MODEL_PROVIDER_MISMATCH},
        ),
        (
            Provider.GEMINI,
            "gemini-nano-banana-2.1",
            "gemini-nano-banana-2.1",
            "caption_and_image",
            MODEL_PROVIDER_MISMATCH,
            {"text_model": MODEL_PROVIDER_MISMATCH},
        ),
        (
            Provider.GEMINI,
            "gemini-3.5-flash-lite",
            "gemini-3.5-flash-lite",
            "caption_and_image",
            MODEL_PROVIDER_MISMATCH,
            {"image_model": MODEL_PROVIDER_MISMATCH},
        ),
        (
            Provider.GEMINI,
            "gemini-3.5-flash-lite",
            None,
            "caption_and_image",
            VALIDATION_FAILED,
            {"image_model": "required"},
        ),
        (
            # An empty string is a named (unknown) model, not an omitted one.
            Provider.GEMINI,
            "gemini-3.5-flash-lite",
            "",
            "caption_and_image",
            MODEL_UNKNOWN,
            {"image_model": MODEL_UNKNOWN},
        ),
        (
            Provider.GEMINI,
            "gemini-3.5-flash-lite",
            "gemini-nano-banana-2.1",
            "caption",
            VALIDATION_FAILED,
            {"image_model": "not_allowed"},
        ),
    ],
)
def test_require_selection_codes(
    tmp_path: Path,
    provider: Provider,
    text_model: str,
    image_model: str | None,
    output: Literal["caption", "caption_and_image"],
    expected_code: str,
    expected_fields: dict[str, str],
) -> None:
    registry = _build_fixture_registry(tmp_path)
    with pytest.raises(ApiError) as exc_info:
        registry.require_selection(provider, text_model, image_model, output)

    err = exc_info.value
    assert err.status == 422
    assert err.code == expected_code
    assert err.details == {"fields": expected_fields}
    assert err.message


def test_require_selection_reports_text_model_before_image_model(tmp_path: Path) -> None:
    registry = _build_fixture_registry(tmp_path)
    with pytest.raises(ApiError) as exc_info:
        registry.require_selection(
            Provider.GEMINI,
            "unknown-text",
            "unknown-image",
            "caption_and_image",
        )
    assert exc_info.value.status == 422
    assert exc_info.value.code == MODEL_UNKNOWN
    assert exc_info.value.details == {"fields": {"text_model": MODEL_UNKNOWN}}


def test_require_selection_valid_echoes_inputs(tmp_path: Path) -> None:
    registry = _build_fixture_registry(tmp_path)

    cap_only = registry.require_selection(
        Provider.OPENAI,
        "gpt-6.2-sol",
        None,
        "caption",
    )
    assert cap_only == Selection(
        provider=Provider.OPENAI,
        text_model="gpt-6.2-sol",
        image_model=None,
    )

    both = registry.require_selection(
        Provider.GEMINI,
        "gemini-3.5-flash-lite",
        "gemini-nano-banana-2.1",
        "caption_and_image",
    )
    assert both == Selection(
        provider=Provider.GEMINI,
        text_model="gemini-3.5-flash-lite",
        image_model="gemini-nano-banana-2.1",
    )


def test_registry_offers_no_fallback(tmp_path: Path) -> None:
    forbidden_substrings = ("fallback", "alternative", "substitute", "suggest", "default")
    public_attrs = [name for name in dir(ModelRegistry) if not name.startswith("_")]
    for attr in public_attrs:
        lower = attr.lower()
        for word in forbidden_substrings:
            assert word not in lower, f"ModelRegistry exposes forbidden attribute {attr!r}"

    registry = _build_fixture_registry(tmp_path)
    # Even when an enabled Gemini text model exists, selecting the disabled one must raise.
    with pytest.raises(ApiError) as exc_info:
        registry.require_selection(
            Provider.GEMINI,
            "gemini-disabled-text",
            "gemini-nano-banana-2.1",
            "caption_and_image",
        )
    assert exc_info.value.status == 422
    assert exc_info.value.code == MODEL_DISABLED


def test_selection_round_trip() -> None:
    clear_registry_cache()
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="development",
        supabase_url="http://127.0.0.1:54321",  # type: ignore[arg-type]
        supabase_anon_key="anon-key",  # type: ignore[arg-type]
        supabase_service_role_key="service-role-key",  # type: ignore[arg-type]
        database_url="postgresql://postgres:postgres@127.0.0.1:54322/postgres",  # type: ignore[arg-type]
        cors_origins=["http://localhost:3000"],
        fake_providers=True,
        git_sha="selection-round-trip",
    )
    registry = get_registry(settings)

    combos = [
        (Provider.GEMINI, "fake-text-gemini", None, "caption"),
        (Provider.GEMINI, "fake-text-gemini", "fake-image-gemini", "caption_and_image"),
        (Provider.OPENAI, "fake-text-openai", None, "caption"),
        (Provider.OPENAI, "fake-text-openai", "fake-image-openai", "caption_and_image"),
    ]
    for provider, text_model, image_model, output in combos:
        sel = registry.require_selection(
            provider,
            text_model,
            image_model,
            output,  # type: ignore[arg-type]
        )
        assert sel.provider == provider
        assert sel.text_model == text_model
        assert sel.image_model == (None if output == "caption" else image_model)
