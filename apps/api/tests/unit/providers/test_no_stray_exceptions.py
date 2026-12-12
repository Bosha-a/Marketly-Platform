"""Ensure no non-ProviderError exception ever escapes any adapter method (T023)."""

from __future__ import annotations

import httpx
import pytest
import respx
from pydantic import SecretStr

from app.providers.base import CaptionRequest, ImageRequest
from app.providers.errors import ProviderError
from app.providers.gemini import GeminiAdapter
from app.providers.openai import OpenAIAdapter

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("provider_name", ["gemini", "openai"])
@pytest.mark.parametrize(
    "scenario",
    ["read_error", "read_timeout", "invalid_json", "status_418"],
)
async def test_adapters_never_leak_stray_exceptions(
    provider_name: str,
    scenario: str,
) -> None:
    if provider_name == "gemini":
        key = SecretStr("AIza" + "SyA" + ("1234567890" * 3) + "ab")
        base_pattern = "https://generativelanguage.googleapis.com"
    else:
        key = SecretStr("sk-" + "proj-" + "0123456789abcdefghij")
        base_pattern = "https://api.openai.com"

    cap_req = CaptionRequest(
        model_id="m-text",
        system_prompt="sys",
        user_prompt="usr",
        max_output_chars=100,
    )
    img_req = ImageRequest(model_id="m-img", prompt="photo", aspect_ratio="1:1")

    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock() as mock,
    ):
        adapter = GeminiAdapter(client) if provider_name == "gemini" else OpenAIAdapter(client)
        route = mock.route(url__startswith=base_pattern)
        if scenario == "read_error":
            route.mock(side_effect=httpx.ReadError("socket reset"))
        elif scenario == "read_timeout":
            route.mock(side_effect=httpx.ReadTimeout("slow socket"))
        elif scenario == "invalid_json":
            route.mock(return_value=httpx.Response(200, content=b"{not-valid-json"))
        else:
            route.mock(return_value=httpx.Response(418, text="I'm a teapot"))

        with pytest.raises(ProviderError):
            await adapter.verify_credentials(key, timeout_s=5.0)
        with pytest.raises(ProviderError):
            await adapter.generate_caption(key, cap_req, timeout_s=5.0)
        with pytest.raises(ProviderError):
            await adapter.generate_image(key, img_req, timeout_s=5.0)
