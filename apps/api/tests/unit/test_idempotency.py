"""Unit tests for canonical request hashing (T004)."""

from __future__ import annotations

import re
from uuid import UUID

from app.generation.idempotency import GENERATION_CREATE_SCOPE, request_hash_for
from app.schemas.brand_kits import Platform
from app.schemas.credentials import Provider
from app.schemas.generations import GenerationCreate

_KIT_ID = UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")


def _sample_body(**overrides: object) -> GenerationCreate:
    payload: dict[str, object] = {
        "brand_kit_id": _KIT_ID,
        "platform": Platform.INSTAGRAM,
        "provider": Provider.GEMINI,
        "text_model": "fake-text-gemini",
        "image_model": "fake-image-gemini",
        "brief": "Launch our seasonal espresso blend this Friday morning.",
        "goal": "promotion",
        "include_hashtags": True,
        "output": "caption_and_image",
    }
    payload.update(overrides)
    return GenerationCreate.model_validate(payload)


def test_request_hash_is_64_lowercase_hex() -> None:
    digest = request_hash_for(GENERATION_CREATE_SCOPE, _sample_body())
    assert re.fullmatch(r"[0-9a-f]{64}", digest) is not None


def test_request_hash_stable_across_key_order() -> None:
    body_a = GenerationCreate.model_validate(
        {
            "output": "caption",
            "include_hashtags": False,
            "goal": "awareness",
            "brief": "Morning brew launch across all branches today.",
            "text_model": "fake-text-gemini",
            "provider": "gemini",
            "platform": "facebook",
            "brand_kit_id": str(_KIT_ID),
        }
    )
    body_b = GenerationCreate.model_validate(
        {
            "brand_kit_id": str(_KIT_ID),
            "platform": "facebook",
            "provider": "gemini",
            "text_model": "fake-text-gemini",
            "brief": "Morning brew launch across all branches today.",
            "goal": "awareness",
            "include_hashtags": False,
            "output": "caption",
        }
    )
    assert request_hash_for(GENERATION_CREATE_SCOPE, body_a) == request_hash_for(
        GENERATION_CREATE_SCOPE, body_b
    )


def test_omitted_defaults_hash_the_same_as_explicit_nulls() -> None:
    omitted = _sample_body(output="caption", image_model=None)
    explicit = _sample_body(
        output="caption",
        image_model=None,
        call_to_action=None,
        logo_overlay=None,
    )
    assert request_hash_for(GENERATION_CREATE_SCOPE, omitted) == request_hash_for(
        GENERATION_CREATE_SCOPE, explicit
    )


def test_different_brief_gives_different_hash() -> None:
    d1 = request_hash_for(
        GENERATION_CREATE_SCOPE,
        _sample_body(brief="First espresso blend brief with enough length."),
    )
    d2 = request_hash_for(
        GENERATION_CREATE_SCOPE,
        _sample_body(brief="Second espresso blend brief with enough length."),
    )
    assert d1 != d2


def test_different_scope_gives_different_hash() -> None:
    body = _sample_body()
    d1 = request_hash_for(GENERATION_CREATE_SCOPE, body)
    d2 = request_hash_for("content.regenerate.v1:11111111-1111-4111-8111-111111111111", body)
    assert d1 != d2


def test_non_ascii_brief_hashes_as_utf8() -> None:
    body = _sample_body(brief="إطلاق خلطة القهوة الصباحية الجديدة في جميع الفروع.")
    digest = request_hash_for(GENERATION_CREATE_SCOPE, body)
    assert re.fullmatch(r"[0-9a-f]{64}", digest) is not None
    assert digest != request_hash_for(GENERATION_CREATE_SCOPE, _sample_body())
