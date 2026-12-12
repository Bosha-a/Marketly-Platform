"""Verify retries hit ONLY the requested model URL (PRV-AC2, SC-002)."""

from __future__ import annotations

import json

import httpx
import pytest
import respx
from pydantic import SecretStr

from app.providers.base import CaptionRequest
from app.providers.errors import ProviderError
from app.providers.gemini import GeminiAdapter
from app.providers.openai import OpenAIAdapter
from app.providers.retry import call_with_retry

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("provider_name", ["gemini", "openai"])
async def test_only_requested_model_called(provider_name: str) -> None:
    cap_req = CaptionRequest(
        model_id="requested-model-1",
        system_prompt="sys",
        user_prompt="usr",
        max_output_chars=120,
    )

    if provider_name == "gemini":
        key = SecretStr("AIza" + "SyA" + ("1234567890" * 3) + "ab")
        expected_url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            "requested-model-1:generateContent"
        )
    else:
        key = SecretStr("sk-" + "proj-" + "0123456789abcdefghij")
        expected_url = "https://api.openai.com/v1/responses"

    async def _no_sleep(delay: float) -> None:
        _ = delay

    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock(assert_all_called=False) as mock,
    ):
        adapter = GeminiAdapter(client) if provider_name == "gemini" else OpenAIAdapter(client)
        target_route = mock.post(expected_url).mock(return_value=httpx.Response(503, text="down"))
        mock.route().mock(
            side_effect=AssertionError("Unexpected call to non-requested URL or method")
        )

        with pytest.raises(ProviderError) as exc_info:
            await call_with_retry(
                lambda t: adapter.generate_caption(key, cap_req, timeout_s=t),
                deadline_s=5.0,
                sleep=_no_sleep,
            )

    assert exc_info.value.code == "provider.unavailable"
    assert target_route.call_count == 3
    for call in target_route.calls:
        assert str(call.request.url) == expected_url
        if provider_name == "openai":
            # OpenAI names the model in the body, so the URL alone proves nothing.
            assert json.loads(call.request.content)["model"] == cap_req.model_id
