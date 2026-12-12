"""Tests for OpenAI organization verification guidance mapping (T021)."""

from __future__ import annotations

import httpx
import pytest
import respx
from pydantic import SecretStr

from app.providers.base import ImageRequest
from app.providers.errors import (
    ORG_VERIFICATION_DETAIL_CODE,
    ORG_VERIFICATION_MESSAGE,
    ORG_VERIFICATION_SETTINGS_URL,
    ProviderError,
    to_api_error,
)
from app.providers.openai import OpenAIAdapter

pytestmark = pytest.mark.anyio


async def test_org_verification_links_settings() -> None:
    key = SecretStr("sk-" + "proj-" + "0123456789abcdefghij")
    img_req = ImageRequest(model_id="gpt-image-1", prompt="studio photo", aspect_ratio="1:1")
    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock() as mock,
    ):
        mock.post("https://api.openai.com/v1/images/generations").mock(
            return_value=httpx.Response(
                403,
                json={
                    "error": {
                        "message": (
                            "Your organization must be verified to use the model `gpt-image-1`. "
                            "Please go to https://platform.openai.com/settings/organization/general"
                        ),
                        "type": "invalid_request_error",
                    }
                },
            )
        )
        with pytest.raises(ProviderError) as exc_info:
            await OpenAIAdapter(client).generate_image(key, img_req, timeout_s=5.0)

    err = exc_info.value
    assert err.code == "provider.model_unavailable"
    assert err.detail_code == ORG_VERIFICATION_DETAIL_CODE

    api_err = to_api_error(err)
    assert api_err.status == 502
    assert api_err.code == "provider.model_unavailable"
    assert api_err.message == ORG_VERIFICATION_MESSAGE
    assert api_err.details == {"settings_url": ORG_VERIFICATION_SETTINGS_URL}
