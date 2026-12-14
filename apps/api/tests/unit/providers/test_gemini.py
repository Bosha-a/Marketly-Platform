"""Unit tests for GeminiAdapter success paths (T011)."""

from __future__ import annotations

import base64
import json

import httpx
import pytest
import respx
from pydantic import SecretStr

from app.providers.base import CaptionRequest, ImageRequest, Usage
from app.providers.errors import ProviderError
from app.providers.gemini import GeminiAdapter

pytestmark = pytest.mark.anyio

_PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\rIDATx\x9cc`\x00\x00\x00"
    b"\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _gemini_key() -> SecretStr:
    return SecretStr("AIza" + "SyA" + ("1234567890" * 3) + "ab")


async def test_gemini_verify_credentials_success() -> None:
    key = _gemini_key()
    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock(assert_all_called=True) as mock,
    ):
        route = mock.get("https://generativelanguage.googleapis.com/v1beta/models").mock(
            return_value=httpx.Response(200, json={"models": []})
        )
        adapter = GeminiAdapter(client)
        await adapter.verify_credentials(key, timeout_s=4.5)

    assert route.called
    req = route.calls[0].request
    assert req.url.params.get("pageSize") == "1"
    assert req.headers.get("x-goog-api-key") == key.get_secret_value()
    timeout_ext = req.extensions.get("timeout", {})
    assert timeout_ext.get("read") == 4.5


async def test_gemini_generate_caption_success_and_usage() -> None:
    key = _gemini_key()
    cap_req = CaptionRequest(
        model_id="gemini-2.5-flash",
        system_prompt="Keep tone upbeat.",
        user_prompt="Write a launch post for iced matcha.",
        max_output_chars=100,
    )
    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock(assert_all_called=True) as mock,
    ):
        route = mock.post(
            "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"
        ).mock(
            return_value=httpx.Response(
                200,
                json={
                    "candidates": [
                        {"content": {"parts": [{"text": "Fresh summer pours are here!"}]}}
                    ],
                    "usageMetadata": {"promptTokenCount": 42, "candidatesTokenCount": 19},
                },
            )
        )
        adapter = GeminiAdapter(client)
        result = await adapter.generate_caption(key, cap_req, timeout_s=12.0)

    assert result.text == "Fresh summer pours are here!"
    assert result.usage == Usage(input_tokens=42, output_tokens=19)
    req = route.calls[0].request
    assert req.headers.get("x-goog-api-key") == key.get_secret_value()
    assert req.extensions.get("timeout", {}).get("read") == 12.0
    body = json.loads(req.content)
    assert body["systemInstruction"] == {"parts": [{"text": "Keep tone upbeat."}]}
    assert body["contents"] == [{"parts": [{"text": "Write a launch post for iced matcha."}]}]
    assert body["generationConfig"]["maxOutputTokens"] == cap_req.max_output_tokens()


async def test_gemini_generate_image_aspect_ratio_mapping_and_decode() -> None:
    key = _gemini_key()
    img_req = ImageRequest(
        model_id="gemini-2.5-flash-image",
        prompt="Minimalist studio bottle photo",
        aspect_ratio="1.91:1",
    )
    encoded = base64.b64encode(_PNG_BYTES).decode("ascii")
    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock(assert_all_called=True) as mock,
    ):
        route = mock.post(
            "https://generativelanguage.googleapis.com/v1beta/models/"
            "gemini-2.5-flash-image:generateContent"
        ).mock(
            return_value=httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "inlineData": {
                                            "mimeType": "image/png",
                                            "data": encoded,
                                        }
                                    }
                                ]
                            }
                        }
                    ],
                    "usageMetadata": {"promptTokenCount": 15, "candidatesTokenCount": 120},
                },
            )
        )
        adapter = GeminiAdapter(client)
        result = await adapter.generate_image(key, img_req, timeout_s=20.0)

    assert result.data == _PNG_BYTES
    assert result.mime_type == "image/png"
    assert result.usage == Usage(input_tokens=15, output_tokens=120)
    req = route.calls[0].request
    assert req.extensions.get("timeout", {}).get("read") == 20.0
    body = json.loads(req.content)
    assert body["generationConfig"]["imageConfig"]["aspectRatio"] == "16:9"


_GEMINI_MODELS_URL = "https://generativelanguage.googleapis.com/v1beta/models"
_GEMINI_CAP_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"
)
_GEMINI_IMG_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-image:generateContent"
)


async def test_gemini_maps_invalid_credentials() -> None:
    key = _gemini_key()
    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock() as mock,
    ):
        for status, body in (
            (
                400,
                {
                    "error": {
                        "status": "INVALID_ARGUMENT",
                        "details": [{"reason": "API_KEY_INVALID"}],
                    }
                },
            ),
            (401, {"error": {"message": "Unauthorized"}}),
            (403, {"error": {"message": "Forbidden"}}),
        ):
            mock.get(_GEMINI_MODELS_URL).mock(return_value=httpx.Response(status, json=body))
            with pytest.raises(ProviderError) as exc_info:
                await GeminiAdapter(client).verify_credentials(key, timeout_s=5.0)
            assert exc_info.value.code == "provider.invalid_credentials"


async def test_gemini_maps_quota_exceeded() -> None:
    key = _gemini_key()
    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock() as mock,
    ):
        mock.get(_GEMINI_MODELS_URL).mock(
            return_value=httpx.Response(
                429,
                json={
                    "error": {
                        "message": "Quota exceeded",
                        "details": [
                            {
                                "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                                "violations": [
                                    {"quotaId": "GenerateRequestsPerDayPerProjectPerModel"}
                                ],
                            },
                        ],
                    }
                },
            )
        )
        with pytest.raises(ProviderError) as exc_info:
            await GeminiAdapter(client).verify_credentials(key, timeout_s=5.0)
        assert exc_info.value.code == "provider.quota_exceeded"


async def test_gemini_maps_rate_limited() -> None:
    key = _gemini_key()
    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock() as mock,
    ):
        mock.get(_GEMINI_MODELS_URL).mock(
            return_value=httpx.Response(
                429,
                json={
                    "error": {
                        "message": "Too many requests",
                        "details": [
                            {
                                "@type": "type.googleapis.com/google.rpc.RetryInfo",
                                "retryDelay": "7s",
                            }
                        ],
                    }
                },
            )
        )
        with pytest.raises(ProviderError) as exc_info:
            await GeminiAdapter(client).verify_credentials(key, timeout_s=5.0)
        assert exc_info.value.code == "provider.rate_limited"
        assert exc_info.value.retry_after == 7.0


async def test_gemini_maps_content_blocked() -> None:
    key = _gemini_key()
    cap_req = CaptionRequest(
        model_id="gemini-2.5-flash",
        system_prompt="sys",
        user_prompt="usr",
        max_output_chars=100,
    )
    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock() as mock,
    ):
        for payload in (
            {"promptFeedback": {"blockReason": "SAFETY"}},
            {"candidates": [{"finishReason": "SAFETY", "content": {"parts": []}}]},
        ):
            mock.post(_GEMINI_CAP_URL).mock(return_value=httpx.Response(200, json=payload))
            with pytest.raises(ProviderError) as exc_info:
                await GeminiAdapter(client).generate_caption(key, cap_req, timeout_s=5.0)
            assert exc_info.value.code == "provider.content_blocked"


async def test_gemini_maps_model_unavailable() -> None:
    key = _gemini_key()
    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock() as mock,
    ):
        mock.get(_GEMINI_MODELS_URL).mock(
            return_value=httpx.Response(404, json={"error": {"message": "Not found"}})
        )
        with pytest.raises(ProviderError) as exc_info:
            await GeminiAdapter(client).verify_credentials(key, timeout_s=5.0)
        assert exc_info.value.code == "provider.model_unavailable"


async def test_gemini_maps_timeout() -> None:
    key = _gemini_key()
    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock() as mock,
    ):
        mock.get(_GEMINI_MODELS_URL).mock(side_effect=httpx.ReadTimeout("timed out"))
        with pytest.raises(ProviderError) as exc_info:
            await GeminiAdapter(client).verify_credentials(key, timeout_s=5.0)
        assert exc_info.value.code == "provider.timeout"


async def test_gemini_maps_unavailable() -> None:
    key = _gemini_key()
    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock() as mock,
    ):
        mock.get(_GEMINI_MODELS_URL).mock(return_value=httpx.Response(503, text="unavailable"))
        with pytest.raises(ProviderError) as exc_503:
            await GeminiAdapter(client).verify_credentials(key, timeout_s=5.0)
        assert exc_503.value.code == "provider.unavailable"

        mock.get(_GEMINI_MODELS_URL).mock(side_effect=httpx.ConnectError("connection dropped"))
        with pytest.raises(ProviderError) as exc_conn:
            await GeminiAdapter(client).verify_credentials(key, timeout_s=5.0)
        assert exc_conn.value.code == "provider.unavailable"


async def test_gemini_maps_bad_response() -> None:
    key = _gemini_key()
    cap_req = CaptionRequest(
        model_id="gemini-2.5-flash",
        system_prompt="sys",
        user_prompt="usr",
        max_output_chars=100,
    )
    img_req = ImageRequest(
        model_id="gemini-2.5-flash-image",
        prompt="coffee",
        aspect_ratio="1:1",
    )
    bad_b64 = base64.b64encode(b"not an image").decode("ascii")
    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock() as mock,
    ):
        mock.post(_GEMINI_CAP_URL).mock(return_value=httpx.Response(200, json={"candidates": []}))
        with pytest.raises(ProviderError) as exc_empty:
            await GeminiAdapter(client).generate_caption(key, cap_req, timeout_s=5.0)
        assert exc_empty.value.code == "provider.bad_response"

        mock.post(_GEMINI_IMG_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {"inlineData": {"mimeType": "image/png", "data": bad_b64}}
                                ]
                            }
                        }
                    ]
                },
            )
        )
        with pytest.raises(ProviderError) as exc_sig:
            await GeminiAdapter(client).generate_image(key, img_req, timeout_s=5.0)
        assert exc_sig.value.code == "provider.bad_response"


async def test_gemini_generate_image_refuses_exact_size_before_any_call() -> None:
    img_req = ImageRequest(
        model_id="gemini-2.5-flash-image",
        prompt="Minimalist studio bottle photo",
        aspect_ratio="4:5",
        size=(1088, 1360),
    )
    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock(assert_all_called=False) as mock,
    ):
        route = mock.post(url__regex=r".*generativelanguage.*")
        with pytest.raises(ValueError, match="aspect ratio"):
            await GeminiAdapter(client).generate_image(_gemini_key(), img_req, timeout_s=30.0)
        assert not route.called
