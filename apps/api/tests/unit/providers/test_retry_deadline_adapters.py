"""Verify hung Gemini and OpenAI routes raise timeout within deadline + 5s (PRV-AC5)."""

from __future__ import annotations

import asyncio
import time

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
async def test_hung_provider_reports_timeout(provider_name: str) -> None:
    cap_req = CaptionRequest(
        model_id="slow-model",
        system_prompt="sys",
        user_prompt="usr",
        max_output_chars=120,
    )
    if provider_name == "gemini":
        key = SecretStr("AIza" + "SyA" + ("1234567890" * 3) + "ab")
        url = "https://generativelanguage.googleapis.com/v1beta/models/slow-model:generateContent"
    else:
        key = SecretStr("sk-" + "proj-" + "0123456789abcdefghij")
        url = "https://api.openai.com/v1/responses"

    never = asyncio.Event()
    entered = False

    async def _hang(request: httpx.Request) -> httpx.Response:
        nonlocal entered
        _ = request
        entered = True
        await never.wait()
        return httpx.Response(200, json={})

    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock(assert_all_called=False) as mock,
    ):
        adapter = GeminiAdapter(client) if provider_name == "gemini" else OpenAIAdapter(client)
        mock.post(url).mock(side_effect=_hang)

        start = time.monotonic()
        with pytest.raises(ProviderError) as exc_info:
            await call_with_retry(
                lambda t: adapter.generate_caption(key, cap_req, timeout_s=t),
                deadline_s=0.3,
            )
        elapsed = time.monotonic() - start

    assert entered is True
    assert exc_info.value.code == "provider.timeout"
    assert elapsed < 5.3
