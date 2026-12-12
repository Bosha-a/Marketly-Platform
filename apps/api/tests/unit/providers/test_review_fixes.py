"""Regression tests for the feature 006 review fixes."""

from __future__ import annotations

import json

import httpx
import pytest
import respx
from pydantic import SecretStr

from app.providers.base import CaptionRequest, ImageRequest
from app.providers.errors import ProviderError
from app.providers.gemini import GeminiAdapter
from app.providers.openai import OpenAIAdapter

pytestmark = pytest.mark.anyio

_GEMINI_MODELS_URL = "https://generativelanguage.googleapis.com/v1beta/models"
_GEMINI_CAP_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/gemini-test:generateContent"
)
_OPENAI_RESPONSES_URL = "https://api.openai.com/v1/responses"


def _gemini_key() -> SecretStr:
    return SecretStr("AIza" + "SyA" + ("1234567890" * 3) + "ab")


def _openai_key() -> SecretStr:
    return SecretStr("sk-" + "proj-" + ("abcdef0123" * 4))


def _caption(model_id: str = "gemini-test") -> CaptionRequest:
    return CaptionRequest(
        model_id=model_id, system_prompt="sys", user_prompt="usr", max_output_chars=200
    )


def _quota_failure(quota_id: str) -> dict[str, object]:
    return {
        "@type": "type.googleapis.com/google.rpc.QuotaFailure",
        "violations": [{"quotaMetric": "generate_content_requests", "quotaId": quota_id}],
    }


async def _gemini_429_code(details: list[dict[str, object]]) -> ProviderError:
    async with httpx.AsyncClient() as client, respx.mock() as mock:
        mock.get(_GEMINI_MODELS_URL).mock(
            return_value=httpx.Response(
                429,
                json={"error": {"status": "RESOURCE_EXHAUSTED", "details": details}},
            )
        )
        with pytest.raises(ProviderError) as exc_info:
            await GeminiAdapter(client).verify_credentials(_gemini_key(), timeout_s=5.0)
        return exc_info.value


async def test_gemini_per_minute_limit_is_rate_limited_not_quota() -> None:
    # Gemini sends QuotaFailure with every 429; a per-minute limit must stay retryable.
    err = await _gemini_429_code(
        [
            _quota_failure("GenerateRequestsPerMinutePerProjectPerModel-FreeTier"),
            {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "12s"},
        ]
    )
    assert err.code == "provider.rate_limited"
    assert err.retry_after == 12.0


async def test_gemini_bare_quota_failure_stays_retryable() -> None:
    # No recognizable window: treat it as a rate limit, not a spent quota.
    err = await _gemini_429_code([{"@type": "type.googleapis.com/google.rpc.QuotaFailure"}])
    assert err.code == "provider.rate_limited"


async def test_gemini_per_day_limit_is_quota_exceeded() -> None:
    err = await _gemini_429_code(
        [
            _quota_failure("GenerateRequestsPerDayPerProjectPerModel-FreeTier"),
            {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "30s"},
        ]
    )
    assert err.code == "provider.quota_exceeded"


async def test_gemini_caption_skips_thought_parts() -> None:
    async with httpx.AsyncClient() as client, respx.mock() as mock:
        mock.post(_GEMINI_CAP_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {"text": "Let me think about the brief...", "thought": True},
                                    {"text": "Launch day is here!"},
                                ]
                            }
                        }
                    ]
                },
            )
        )
        result = await GeminiAdapter(client).generate_caption(
            _gemini_key(), _caption(), timeout_s=5.0
        )
    assert result.text == "Launch day is here!"


async def test_openai_refusal_is_content_blocked() -> None:
    async with httpx.AsyncClient() as client, respx.mock() as mock:
        mock.post(_OPENAI_RESPONSES_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "output": [
                        {
                            "type": "message",
                            "content": [{"type": "refusal", "refusal": "I can't help with that."}],
                        }
                    ]
                },
            )
        )
        with pytest.raises(ProviderError) as exc_info:
            await OpenAIAdapter(client).generate_caption(
                _openai_key(), _caption("gpt-test"), timeout_s=5.0
            )
    assert exc_info.value.code == "provider.content_blocked"


async def test_openai_reasoning_only_output_is_bad_response() -> None:
    async with httpx.AsyncClient() as client, respx.mock() as mock:
        mock.post(_OPENAI_RESPONSES_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "status": "incomplete",
                    "output": [{"type": "reasoning", "summary": []}],
                },
            )
        )
        with pytest.raises(ProviderError) as exc_info:
            await OpenAIAdapter(client).generate_caption(
                _openai_key(), _caption("gpt-test"), timeout_s=5.0
            )
    assert exc_info.value.code == "provider.bad_response"


@pytest.mark.parametrize(
    "model_id",
    ["", "../files", "models/x", "a b", "x?key=1", "x#frag", "x" * 101, "-leading-dash"],
)
def test_unsafe_model_ids_are_rejected(model_id: str) -> None:
    with pytest.raises(ValueError):
        _caption(model_id)
    with pytest.raises(ValueError):
        ImageRequest(model_id=model_id, prompt="p", aspect_ratio="1:1")


@pytest.mark.parametrize(
    "model_id", ["gemini-3.5-flash-lite", "gpt-image-2.5-flare", "fake-text-gemini", "A1_b.c"]
)
def test_catalog_style_model_ids_are_accepted(model_id: str) -> None:
    assert _caption(model_id).model_id == model_id


@pytest.mark.parametrize(
    "finish_reason", ["IMAGE_SAFETY", "IMAGE_PROHIBITED_CONTENT", "IMAGE_RECITATION"]
)
async def test_gemini_image_refusal_is_content_blocked(finish_reason: str) -> None:
    async with httpx.AsyncClient() as client, respx.mock() as mock:
        mock.post(_GEMINI_CAP_URL).mock(
            return_value=httpx.Response(
                200, json={"candidates": [{"finishReason": finish_reason, "content": {}}]}
            )
        )
        with pytest.raises(ProviderError) as exc_info:
            await GeminiAdapter(client).generate_image(
                _gemini_key(),
                ImageRequest(model_id="gemini-test", prompt="p", aspect_ratio="1:1"),
                timeout_s=5.0,
            )
    assert exc_info.value.code == "provider.content_blocked"


async def test_gemini_image_with_no_image_is_still_bad_response() -> None:
    async with httpx.AsyncClient() as client, respx.mock() as mock:
        mock.post(_GEMINI_CAP_URL).mock(
            return_value=httpx.Response(
                200, json={"candidates": [{"finishReason": "STOP", "content": {"parts": []}}]}
            )
        )
        with pytest.raises(ProviderError) as exc_info:
            await GeminiAdapter(client).generate_image(
                _gemini_key(),
                ImageRequest(model_id="gemini-test", prompt="p", aspect_ratio="1:1"),
                timeout_s=5.0,
            )
    assert exc_info.value.code == "provider.bad_response"


@pytest.mark.parametrize(("chars", "expected"), [(1, 16), (30, 16), (300, 100)])
async def test_openai_output_tokens_never_below_16(chars: int, expected: int) -> None:
    async with httpx.AsyncClient() as client, respx.mock() as mock:
        route = mock.post(_OPENAI_RESPONSES_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "output": [
                        {"type": "message", "content": [{"type": "output_text", "text": "Hi"}]}
                    ]
                },
            )
        )
        await OpenAIAdapter(client).generate_caption(
            _openai_key(),
            CaptionRequest(
                model_id="gpt-test", system_prompt="s", user_prompt="u", max_output_chars=chars
            ),
            timeout_s=5.0,
        )
    assert json.loads(route.calls[0].request.content)["max_output_tokens"] == expected


@pytest.mark.parametrize("provider_name", ["gemini", "openai"])
async def test_redirect_on_key_check_is_not_success(provider_name: str) -> None:
    # Redirects are never followed, so a 3xx must not count as an accepted key.
    url = _GEMINI_MODELS_URL if provider_name == "gemini" else "https://api.openai.com/v1/models"
    async with httpx.AsyncClient(follow_redirects=False) as client, respx.mock() as mock:
        mock.get(url__startswith=url).mock(
            return_value=httpx.Response(
                302, headers={"Location": "https://elsewhere.example/"}, json={"data": []}
            )
        )
        adapter = GeminiAdapter(client) if provider_name == "gemini" else OpenAIAdapter(client)
        key = _gemini_key() if provider_name == "gemini" else _openai_key()
        with pytest.raises(ProviderError) as exc_info:
            await adapter.verify_credentials(key, timeout_s=5.0)
    assert exc_info.value.code == "provider.bad_response"
