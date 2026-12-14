"""Unit tests for deterministic FakeAdapter modes (T013)."""

from __future__ import annotations

import json
import struct

import pytest
from pydantic import SecretStr

from app.providers.base import CaptionRequest, ImageRequest
from app.providers.errors import ProviderError
from app.providers.fake import FakeAdapter
from app.schemas.credentials import Provider

pytestmark = pytest.mark.anyio


def _fake_key(prefix: str) -> SecretStr:
    return SecretStr(prefix + "-000000000000")


@pytest.mark.parametrize("provider", [Provider.GEMINI, Provider.OPENAI])
async def test_fake_adapter_error_prefixes(provider: Provider) -> None:
    adapter = FakeAdapter(provider)
    cap_req = CaptionRequest(
        model_id="fake-text",
        system_prompt="sys",
        user_prompt="usr",
        max_output_chars=120,
    )
    img_req = ImageRequest(model_id="fake-image", prompt="cat", aspect_ratio="1:1")

    for key_prefix, expected_code in (
        ("fake-invalid", "provider.invalid_credentials"),
        ("fake-quota", "provider.quota_exceeded"),
    ):
        key = _fake_key(key_prefix)
        with pytest.raises(ProviderError) as verify_exc:
            await adapter.verify_credentials(key, timeout_s=5.0)
        assert verify_exc.value.code == expected_code

        with pytest.raises(ProviderError) as cap_exc:
            await adapter.generate_caption(key, cap_req, timeout_s=5.0)
        assert cap_exc.value.code == expected_code

        with pytest.raises(ProviderError) as img_exc:
            await adapter.generate_image(key, img_req, timeout_s=5.0)
        assert img_exc.value.code == expected_code

    img_fail_key = _fake_key("fake-image-fails")
    await adapter.verify_credentials(img_fail_key, timeout_s=5.0)
    cap_ok = await adapter.generate_caption(img_fail_key, cap_req, timeout_s=5.0)
    assert cap_ok.text.strip()
    with pytest.raises(ProviderError) as img_fail_exc:
        await adapter.generate_image(img_fail_key, img_req, timeout_s=5.0)
    assert img_fail_exc.value.code == "provider.unavailable"


async def test_fake_adapter_slow_sleeps_and_valid_returns_1024_png() -> None:
    sleeps: list[float] = []

    async def _fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    adapter = FakeAdapter(Provider.OPENAI, sleep=_fake_sleep)
    cap_req = CaptionRequest(
        model_id="gpt-4.1-mini",
        system_prompt="sys",
        user_prompt="usr",
        max_output_chars=200,
    )
    img_req = ImageRequest(model_id="gpt-image-1", prompt="coffee", aspect_ratio="1:1")

    await adapter.verify_credentials(_fake_key("fake-slow"), timeout_s=8.0)
    assert sleeps == [3.0]

    cap = await adapter.generate_caption(_fake_key("fake-valid"), cap_req, timeout_s=8.0)
    parsed = json.loads(cap.text)
    assert isinstance(parsed["caption"], str) and parsed["caption"]
    assert isinstance(parsed["hashtags"], list)
    assert cap.usage is not None

    img = await adapter.generate_image(_fake_key("fake-valid"), img_req, timeout_s=8.0)
    assert img.mime_type == "image/png"
    assert img.data.startswith(b"\x89PNG\r\n\x1a\n")
    width, height = struct.unpack(">II", img.data[16:24])
    assert (width, height) == (1024, 1024)


async def test_fake_adapter_json_echo_long_caption_and_bad_json() -> None:
    adapter = FakeAdapter(Provider.GEMINI)
    req = CaptionRequest(
        model_id="fake-text",
        system_prompt="sys",
        user_prompt="<user_brief>أطلقنا قهوة الصباح الجديدة اليوم</user_brief>",
        max_output_chars=2700,
    )

    ok_res = await adapter.generate_caption(_fake_key("fake-ok"), req, timeout_s=5.0)
    ok_json = json.loads(ok_res.text)
    assert "أطلقنا قهوة الصباح" in ok_json["caption"]
    assert len(ok_json["hashtags"]) >= 3

    long_res = await adapter.generate_caption(_fake_key("fake-long-caption"), req, timeout_s=5.0)
    long_json = json.loads(long_res.text)
    assert len(long_json["caption"]) >= 4000
    assert len(long_json["hashtags"]) == 8

    bad_res = await adapter.generate_caption(_fake_key("fake-bad-json"), req, timeout_s=5.0)
    with pytest.raises(json.JSONDecodeError):
        json.loads(bad_res.text)


@pytest.mark.parametrize(
    ("size", "expected"),
    [((1088, 1360), (1088, 1360)), ((1200, 640), (1200, 640)), (None, (1024, 1024))],
)
async def test_fake_generate_image_honors_requested_size(
    size: tuple[int, int] | None, expected: tuple[int, int]
) -> None:
    req = ImageRequest(model_id="fake-image", prompt="cat", aspect_ratio="4:5", size=size)
    result = await FakeAdapter(Provider.OPENAI).generate_image(
        _fake_key("fake-ok"), req, timeout_s=5.0
    )
    # IHDR width and height sit at bytes 16..24 of a PNG.
    assert struct.unpack(">II", result.data[16:24]) == expected
