"""Security tests for provider key redaction and exception-chain stripping (T022)."""

from __future__ import annotations

import logging
from typing import Any

import httpx
import pytest
import respx
from pydantic import SecretStr

from app.providers.errors import PROVIDER_MESSAGES, ProviderError, to_api_error
from app.providers.gemini import GeminiAdapter
from app.providers.openai import OpenAIAdapter

pytestmark = [pytest.mark.security, pytest.mark.anyio]


def _walk_exception_chain(err: BaseException) -> list[Any]:
    seen: list[Any] = []
    cur: BaseException | None = err
    while cur is not None:
        if cur is not err:
            seen.append(cur)
        for attr in ("request", "response"):
            val = getattr(cur, attr, None)
            if val is not None:
                seen.append(val)
        nxt = cur.__cause__ or cur.__context__
        cur = nxt
    return seen


@pytest.mark.parametrize("provider_name", ["gemini", "openai"])
@pytest.mark.parametrize("failure_kind", ["http_error", "timeout", "connect_error"])
async def test_provider_failures_redact_key_and_strip_exception_chains(
    provider_name: str,
    failure_kind: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    if provider_name == "gemini":
        raw_key = "AIza" + "SyA" + ("9876543210" * 3) + "xy"
        url = "https://generativelanguage.googleapis.com/v1beta/models"
    else:
        raw_key = "sk-" + "proj-" + "REDACTME9876543210AB"
        url = "https://api.openai.com/v1/models"

    leaked_fragment = f"upstream error echoing key {raw_key} verbatim"
    caplog.set_level(logging.DEBUG)

    async with (
        httpx.AsyncClient(follow_redirects=False) as client,
        respx.mock() as mock,
    ):
        adapter = GeminiAdapter(client) if provider_name == "gemini" else OpenAIAdapter(client)
        if failure_kind == "http_error":
            mock.get(url).mock(
                return_value=httpx.Response(500, json={"error": {"message": leaked_fragment}})
            )
        elif failure_kind == "timeout":
            dummy_req = httpx.Request("GET", url, headers={"x-api-key": raw_key})
            mock.get(url).mock(side_effect=httpx.ReadTimeout(leaked_fragment, request=dummy_req))
        else:
            dummy_req = httpx.Request("GET", url, headers={"x-api-key": raw_key})
            mock.get(url).mock(side_effect=httpx.ConnectError(leaked_fragment, request=dummy_req))

        with pytest.raises(ProviderError) as exc_info:
            await adapter.verify_credentials(SecretStr(raw_key), timeout_s=5.0)

    err = exc_info.value
    if err.detail is not None:
        assert raw_key not in err.detail
    assert raw_key not in caplog.text

    api_err = to_api_error(err)
    assert api_err.message == PROVIDER_MESSAGES[err.code]
    assert raw_key not in api_err.message
    assert "upstream error" not in api_err.message

    assert err.__cause__ is None
    assert err.__context__ is None
    assert _walk_exception_chain(err) == []
