"""Interface conformance, key statelessness, and get_adapter factory tests (T014)."""

from __future__ import annotations

import httpx
import pytest
import respx
from pydantic import SecretStr

from app.config import Settings
from app.providers import close_http_client, get_adapter, open_http_client
from app.providers.base import ProviderAdapter
from app.providers.fake import FakeAdapter
from app.providers.gemini import GeminiAdapter
from app.providers.openai import OpenAIAdapter
from app.schemas.credentials import Provider

pytestmark = pytest.mark.anyio


def _settings(*, fake_providers: bool) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="development",
        supabase_url="http://127.0.0.1:54321",  # type: ignore[arg-type]
        supabase_anon_key="anon-key",  # type: ignore[arg-type]
        supabase_service_role_key="service-role-key",  # type: ignore[arg-type]
        database_url="postgresql://postgres:postgres@127.0.0.1:54322/postgres",  # type: ignore[arg-type]
        cors_origins=["http://localhost:3000"],
        fake_providers=fake_providers,
    )


async def test_all_adapters_satisfy_protocol_and_retain_no_key_references() -> None:
    gemini_secret = "AIza" + "SyA" + ("1234567890" * 3) + "ab"
    openai_secret = "sk-" + "proj-" + "0123456789abcdefghij"

    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock(assert_all_called=True) as mock,
    ):
        mock.get("https://generativelanguage.googleapis.com/v1beta/models").mock(
            return_value=httpx.Response(200, json={"models": []})
        )
        mock.get("https://api.openai.com/v1/models").mock(
            return_value=httpx.Response(200, json={"data": []})
        )

        gemini = GeminiAdapter(client)
        openai = OpenAIAdapter(client)
        fake = FakeAdapter(Provider.GEMINI)

        for adapter in (gemini, openai, fake):
            assert isinstance(adapter, ProviderAdapter)

        await gemini.verify_credentials(SecretStr(gemini_secret), timeout_s=5.0)
        await openai.verify_credentials(SecretStr(openai_secret), timeout_s=5.0)
        await fake.verify_credentials(SecretStr("fake-" + "valid-" + "0" * 12), timeout_s=5.0)

        for adapter, secret in ((gemini, gemini_secret), (openai, openai_secret)):
            for attr_val in vars(adapter).values():
                assert not isinstance(attr_val, SecretStr)
                assert secret not in repr(attr_val)


async def test_get_adapter_switches_between_fake_and_real_adapters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await open_http_client()
    try:
        monkeypatch.setattr("app.providers.get_settings", lambda: _settings(fake_providers=True))
        assert isinstance(get_adapter(Provider.GEMINI), FakeAdapter)
        assert isinstance(get_adapter(Provider.OPENAI), FakeAdapter)

        monkeypatch.setattr("app.providers.get_settings", lambda: _settings(fake_providers=False))
        assert isinstance(get_adapter(Provider.GEMINI), GeminiAdapter)
        assert isinstance(get_adapter(Provider.OPENAI), OpenAIAdapter)
    finally:
        await close_http_client()


def test_image_request_size_defaults_to_none() -> None:
    from app.providers.base import ImageRequest

    assert ImageRequest(model_id="m", prompt="p", aspect_ratio="1:1").size is None


@pytest.mark.parametrize("size", [(256, 256), (1088, 1360), (4096, 4096)])
def test_image_request_size_accepts_valid_sides(size: tuple[int, int]) -> None:
    from app.providers.base import ImageRequest

    assert ImageRequest(model_id="m", prompt="p", aspect_ratio="1:1", size=size).size == size


@pytest.mark.parametrize("size", [(255, 1024), (1024, 4097), (0, 1024), (-1, 1024)])
def test_image_request_size_rejects_out_of_range_sides(size: tuple[int, int]) -> None:
    from app.providers.base import ImageRequest

    with pytest.raises(ValueError, match="size"):
        ImageRequest(model_id="m", prompt="p", aspect_ratio="1:1", size=size)
