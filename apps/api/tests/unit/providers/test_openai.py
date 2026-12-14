"""Unit tests for OpenAIAdapter success paths (T012)."""

from __future__ import annotations

import base64
import json

import httpx
import pytest
import respx
from pydantic import SecretStr

from app.providers.base import AspectRatio, CaptionRequest, ImageRequest, Usage
from app.providers.errors import ProviderError
from app.providers.openai import OpenAIAdapter

pytestmark = pytest.mark.anyio

_PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\rIDATx\x9cc`\x00\x00\x00"
    b"\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _openai_key() -> SecretStr:
    return SecretStr("sk-" + "proj-" + "0123456789abcdefghij")


async def test_openai_verify_credentials_success() -> None:
    key = _openai_key()
    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock(assert_all_called=True) as mock,
    ):
        route = mock.get("https://api.openai.com/v1/models").mock(
            return_value=httpx.Response(200, json={"data": []})
        )
        adapter = OpenAIAdapter(client)
        await adapter.verify_credentials(key, timeout_s=5.0)

    assert route.called
    req = route.calls[0].request
    assert req.headers.get("authorization") == f"Bearer {key.get_secret_value()}"
    assert req.extensions.get("timeout", {}).get("read") == 5.0


async def test_openai_generate_caption_success_and_usage() -> None:
    key = _openai_key()
    cap_req = CaptionRequest(
        model_id="gpt-4.1-mini",
        system_prompt="Concise LinkedIn voice.",
        user_prompt="Announce our new mobile app release.",
        max_output_chars=150,
    )
    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock(assert_all_called=True) as mock,
    ):
        route = mock.post("https://api.openai.com/v1/responses").mock(
            return_value=httpx.Response(
                200,
                json={
                    "output": [
                        {"type": "reasoning", "summary": [{"type": "summary_text", "text": "x"}]},
                        {
                            "type": "message",
                            "content": [{"type": "output_text", "text": "We just shipped v2.0!"}],
                        },
                    ],
                    "usage": {"input_tokens": 31, "output_tokens": 11},
                },
            )
        )
        adapter = OpenAIAdapter(client)
        result = await adapter.generate_caption(key, cap_req, timeout_s=15.0)

    assert result.text == "We just shipped v2.0!"
    assert result.usage == Usage(input_tokens=31, output_tokens=11)
    req = route.calls[0].request
    assert req.headers.get("authorization") == f"Bearer {key.get_secret_value()}"
    assert req.extensions.get("timeout", {}).get("read") == 15.0
    body = json.loads(req.content)
    assert body["model"] == "gpt-4.1-mini"
    assert body["instructions"] == "Concise LinkedIn voice."
    assert body["input"] == "Announce our new mobile app release."
    assert body["max_output_tokens"] == cap_req.max_output_tokens()
    assert body["store"] is False


@pytest.mark.parametrize(
    ("aspect_ratio", "expected_size"),
    [
        ("1:1", "1024x1024"),
        ("4:5", "1024x1536"),
        ("1.91:1", "1536x1024"),
    ],
)
async def test_openai_generate_image_sizes_and_decode(
    aspect_ratio: AspectRatio,
    expected_size: str,
) -> None:
    key = _openai_key()
    img_req = ImageRequest(
        model_id="gpt-image-1",
        prompt="Editorial coffee flatlay",
        aspect_ratio=aspect_ratio,
    )
    encoded = base64.b64encode(_PNG_BYTES).decode("ascii")
    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock(assert_all_called=True) as mock,
    ):
        route = mock.post("https://api.openai.com/v1/images/generations").mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": [{"b64_json": encoded}],
                    "usage": {"input_tokens": 22, "output_tokens": 200},
                },
            )
        )
        adapter = OpenAIAdapter(client)
        result = await adapter.generate_image(key, img_req, timeout_s=30.0)

    assert result.data == _PNG_BYTES
    assert result.mime_type == "image/png"
    assert result.usage == Usage(input_tokens=22, output_tokens=200)
    req = route.calls[0].request
    assert req.extensions.get("timeout", {}).get("read") == 30.0
    body = json.loads(req.content)
    assert body["model"] == "gpt-image-1"
    assert body["size"] == expected_size
    assert body["output_format"] == "png"


_OPENAI_MODELS_URL = "https://api.openai.com/v1/models"
_OPENAI_CAP_URL = "https://api.openai.com/v1/responses"
_OPENAI_IMG_URL = "https://api.openai.com/v1/images/generations"


async def test_openai_maps_invalid_credentials() -> None:
    key = _openai_key()
    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock() as mock,
    ):
        mock.get(_OPENAI_MODELS_URL).mock(
            return_value=httpx.Response(401, json={"error": {"message": "Invalid API key"}})
        )
        with pytest.raises(ProviderError) as exc_info:
            await OpenAIAdapter(client).verify_credentials(key, timeout_s=5.0)
        assert exc_info.value.code == "provider.invalid_credentials"


async def test_openai_maps_quota_exceeded() -> None:
    key = _openai_key()
    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock() as mock,
    ):
        mock.get(_OPENAI_MODELS_URL).mock(
            return_value=httpx.Response(
                429,
                json={"error": {"code": "insufficient_quota", "message": "Exceeded quota"}},
            )
        )
        with pytest.raises(ProviderError) as exc_info:
            await OpenAIAdapter(client).verify_credentials(key, timeout_s=5.0)
        assert exc_info.value.code == "provider.quota_exceeded"


async def test_openai_maps_rate_limited() -> None:
    key = _openai_key()
    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock() as mock,
    ):
        mock.get(_OPENAI_MODELS_URL).mock(
            return_value=httpx.Response(
                429,
                headers={"Retry-After": "7"},
                json={"error": {"code": "rate_limit_exceeded", "message": "Rate limit"}},
            )
        )
        with pytest.raises(ProviderError) as exc_info:
            await OpenAIAdapter(client).verify_credentials(key, timeout_s=5.0)
        assert exc_info.value.code == "provider.rate_limited"
        assert exc_info.value.retry_after == 7.0


async def test_openai_maps_content_blocked() -> None:
    key = _openai_key()
    cap_req = CaptionRequest(
        model_id="gpt-4.1-mini",
        system_prompt="sys",
        user_prompt="usr",
        max_output_chars=100,
    )
    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock() as mock,
    ):
        for err_code in ("content_policy_violation", "moderation_blocked"):
            mock.post(_OPENAI_CAP_URL).mock(
                return_value=httpx.Response(
                    400,
                    json={"error": {"code": err_code, "message": "Safety block"}},
                )
            )
            with pytest.raises(ProviderError) as exc_info:
                await OpenAIAdapter(client).generate_caption(key, cap_req, timeout_s=5.0)
            assert exc_info.value.code == "provider.content_blocked"


async def test_openai_maps_model_unavailable() -> None:
    key = _openai_key()
    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock() as mock,
    ):
        mock.get(_OPENAI_MODELS_URL).mock(
            return_value=httpx.Response(404, json={"error": {"message": "No such model"}})
        )
        with pytest.raises(ProviderError) as exc_info:
            await OpenAIAdapter(client).verify_credentials(key, timeout_s=5.0)
        assert exc_info.value.code == "provider.model_unavailable"


async def test_openai_maps_timeout() -> None:
    key = _openai_key()
    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock() as mock,
    ):
        mock.get(_OPENAI_MODELS_URL).mock(side_effect=httpx.ReadTimeout("timed out"))
        with pytest.raises(ProviderError) as exc_info:
            await OpenAIAdapter(client).verify_credentials(key, timeout_s=5.0)
        assert exc_info.value.code == "provider.timeout"


async def test_openai_maps_unavailable() -> None:
    key = _openai_key()
    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock() as mock,
    ):
        mock.get(_OPENAI_MODELS_URL).mock(return_value=httpx.Response(503, text="down"))
        with pytest.raises(ProviderError) as exc_503:
            await OpenAIAdapter(client).verify_credentials(key, timeout_s=5.0)
        assert exc_503.value.code == "provider.unavailable"

        mock.get(_OPENAI_MODELS_URL).mock(side_effect=httpx.ConnectError("reset"))
        with pytest.raises(ProviderError) as exc_conn:
            await OpenAIAdapter(client).verify_credentials(key, timeout_s=5.0)
        assert exc_conn.value.code == "provider.unavailable"


async def test_openai_maps_bad_response() -> None:
    key = _openai_key()
    cap_req = CaptionRequest(
        model_id="gpt-4.1-mini",
        system_prompt="sys",
        user_prompt="usr",
        max_output_chars=100,
    )
    img_req = ImageRequest(model_id="gpt-image-1", prompt="coffee", aspect_ratio="1:1")
    bad_b64 = base64.b64encode(b"not a png").decode("ascii")
    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock() as mock,
    ):
        mock.post(_OPENAI_CAP_URL).mock(return_value=httpx.Response(200, json={"output": []}))
        with pytest.raises(ProviderError) as exc_cap:
            await OpenAIAdapter(client).generate_caption(key, cap_req, timeout_s=5.0)
        assert exc_cap.value.code == "provider.bad_response"

        mock.post(_OPENAI_IMG_URL).mock(return_value=httpx.Response(200, json={"data": []}))
        with pytest.raises(ProviderError) as exc_img_empty:
            await OpenAIAdapter(client).generate_image(key, img_req, timeout_s=5.0)
        assert exc_img_empty.value.code == "provider.bad_response"

        mock.post(_OPENAI_IMG_URL).mock(
            return_value=httpx.Response(200, json={"data": [{"b64_json": bad_b64}]})
        )
        with pytest.raises(ProviderError) as exc_img_sig:
            await OpenAIAdapter(client).generate_image(key, img_req, timeout_s=5.0)
        assert exc_img_sig.value.code == "provider.bad_response"


async def test_openai_generate_image_sends_exact_size_when_set() -> None:
    img_req = ImageRequest(
        model_id="gpt-image-1",
        prompt="Editorial coffee flatlay",
        aspect_ratio="4:5",
        size=(1088, 1360),
    )
    encoded = base64.b64encode(_PNG_BYTES).decode("ascii")
    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock(assert_all_called=True) as mock,
    ):
        route = mock.post("https://api.openai.com/v1/images/generations").mock(
            return_value=httpx.Response(200, json={"data": [{"b64_json": encoded}]})
        )
        await OpenAIAdapter(client).generate_image(_openai_key(), img_req, timeout_s=30.0)

    assert json.loads(route.calls[0].request.content)["size"] == "1088x1360"
