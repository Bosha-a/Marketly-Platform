"""Integration tests for GET and PUT /api/v1/credentials endpoints (T012)."""

from __future__ import annotations

import asyncio
import subprocess
from collections.abc import Awaitable, Callable
from uuid import UUID

import httpx
import pytest
from httpx import ASGITransport

from app.config import Settings
from app.main import create_app
from tests.integration.conftest import TestUser

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


async def test_credentials_get_and_put_flows_us1(
    api: httpx.AsyncClient,
    integration_settings: Settings,
    user_a: TestUser,
) -> None:
    headers = {"Authorization": f"Bearer {user_a.token}"}

    # Initial GET returns both providers in enum order, unconfigured.
    initial = await api.get("/api/v1/credentials", headers=headers)
    assert initial.status_code == 200
    items = initial.json()["items"]
    assert [item["provider"] for item in items] == ["gemini", "openai"]
    assert all(item["configured"] is False for item in items)

    # PUT valid fake key -> 200 valid with hint ...0000.
    valid_key = "fake-" + "valid-" + "0" * 12
    put_valid = await api.put(
        "/api/v1/credentials/openai",
        headers=headers,
        json={"api_key": valid_key},
    )
    assert put_valid.status_code == 200
    assert valid_key not in put_valid.text
    valid_body = put_valid.json()
    assert valid_body["provider"] == "openai"
    assert valid_body["configured"] is True
    assert valid_body["status"] == "valid"
    assert valid_body["key_hint"] == "…0000"
    assert valid_body["last_error_code"] is None
    assert valid_body["last_verified_at"] is not None

    # PUT invalid fake key -> 200 invalid, key retained (KEY-AC4).
    invalid_key = "fake-" + "invalid-" + "0" * 10
    put_invalid = await api.put(
        "/api/v1/credentials/openai",
        headers=headers,
        json={"api_key": invalid_key},
    )
    assert put_invalid.status_code == 200
    assert invalid_key not in put_invalid.text
    invalid_body = put_invalid.json()
    assert invalid_body["status"] == "invalid"
    assert invalid_body["last_error_code"] == "provider.invalid_credentials"

    after_invalid = await api.get("/api/v1/credentials", headers=headers)
    assert after_invalid.status_code == 200
    openai_after = next(i for i in after_invalid.json()["items"] if i["provider"] == "openai")
    assert openai_after["configured"] is True
    assert openai_after["status"] == "invalid"

    # Padded wrong-format key for gemini -> 422 credentials.bad_format, nothing stored.
    bad_key = "  not-a-key-at-all-xxxx  "
    put_bad = await api.put(
        "/api/v1/credentials/gemini",
        headers=headers,
        json={"api_key": bad_key},
    )
    assert put_bad.status_code == 422
    assert "not-a-key-at-all-xxxx" not in put_bad.text
    bad_err = put_bad.json()["error"]
    assert bad_err["code"] == "credentials.bad_format"
    assert bad_err["details"] == {"fields": ["api_key"]}

    after_bad = await api.get("/api/v1/credentials", headers=headers)
    gemini_after = next(i for i in after_bad.json()["items"] if i["provider"] == "gemini")
    assert gemini_after["configured"] is False

    # Unknown provider -> 422 validation.failed naming provider.
    put_unknown = await api.put(
        "/api/v1/credentials/anthropic",
        headers=headers,
        json={"api_key": valid_key},
    )
    assert put_unknown.status_code == 422
    assert put_unknown.json()["error"]["code"] == "validation.failed"
    assert "provider" in put_unknown.json()["error"]["details"]["fields"]

    # PUT fake-slow-... with verify_timeout_s=1 -> 502 provider.timeout, key_saved=true.
    slow_settings = integration_settings.model_copy(update={"verify_timeout_s": 1.0})
    slow_app = create_app(slow_settings)
    slow_key = "fake-" + "slow-" + "0" * 12
    async with (
        slow_app.router.lifespan_context(slow_app),
        httpx.AsyncClient(
            transport=ASGITransport(app=slow_app),
            base_url="http://test",
        ) as slow_client,
    ):
        put_slow = await slow_client.put(
            "/api/v1/credentials/openai",
            headers=headers,
            json={"api_key": slow_key},
        )
        assert put_slow.status_code == 502
        assert slow_key not in put_slow.text
        slow_err = put_slow.json()["error"]
        assert slow_err["code"] == "provider.timeout"
        assert slow_err["details"] == {"key_saved": True}

        after_slow = await slow_client.get("/api/v1/credentials", headers=headers)
        openai_slow = next(i for i in after_slow.json()["items"] if i["provider"] == "openai")
        assert openai_slow["configured"] is True
        assert openai_slow["status"] == "unverified"


async def test_credentials_replace_concurrent_verify_and_delete_us2(
    api: httpx.AsyncClient,
    integration_settings: Settings,
    user_a: TestUser,
    user_b: TestUser,
) -> None:
    headers = {"Authorization": f"Bearer {user_a.token}"}
    secret_name = f"provider_key:{user_a.id}:openai"

    def _query_vault(sql: str) -> str:
        proc = subprocess.run(
            [
                "docker",
                "exec",
                "supabase_db_marketly-el-posts",
                "psql",
                "-U",
                "postgres",
                "-d",
                "postgres",
                "-t",
                "-A",
                "-c",
                sql,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        return proc.stdout.strip()

    # Verify with no key -> 409 credentials.missing
    verify_missing = await api.post("/api/v1/credentials/openai/verify", headers=headers)
    assert verify_missing.status_code == 409
    assert verify_missing.json()["error"]["code"] == "credentials.missing"

    # First save valid key -> remember vault_secret_id
    first_key = "fake-" + "valid-" + "0" * 11 + "1"
    r1 = await api.put(
        "/api/v1/credentials/openai",
        headers=headers,
        json={"api_key": first_key},
    )
    assert r1.status_code == 200
    assert r1.json()["status"] == "valid"

    sid_1 = UUID(
        _query_vault(
            f"select vault_secret_id from public.provider_credentials "
            f"where user_id = '{user_a.id}' and provider = 'openai';"
        )
    )

    # Replace with invalid key -> keeps 1 secret and exact same vault_secret_id (KEY-AC6)
    second_key = "fake-" + "invalid-" + "0" * 9 + "2"
    r2 = await api.put(
        "/api/v1/credentials/openai",
        headers=headers,
        json={"api_key": second_key},
    )
    assert r2.status_code == 200
    assert r2.json()["status"] == "invalid"
    assert r2.json()["last_error_code"] == "provider.invalid_credentials"

    sid_2 = UUID(
        _query_vault(
            f"select vault_secret_id from public.provider_credentials "
            f"where user_id = '{user_a.id}' and provider = 'openai';"
        )
    )
    assert sid_2 == sid_1
    assert _query_vault(f"select count(*) from vault.secrets where name = '{secret_name}';") == "1"

    # Verify stored invalid key -> 200 invalid
    ver_invalid = await api.post("/api/v1/credentials/openai/verify", headers=headers)
    assert ver_invalid.status_code == 200
    assert ver_invalid.json()["status"] == "invalid"

    # Two concurrent PUTs -> 1 secret remains holding one of the saved keys
    k_c1 = "fake-" + "valid-" + "0" * 11 + "3"
    k_c2 = "fake-" + "valid-" + "0" * 11 + "4"
    c1, c2 = await asyncio.gather(
        api.put("/api/v1/credentials/openai", headers=headers, json={"api_key": k_c1}),
        api.put("/api/v1/credentials/openai", headers=headers, json={"api_key": k_c2}),
    )
    assert c1.status_code == 200
    assert c2.status_code == 200
    assert _query_vault(f"select count(*) from vault.secrets where name = '{secret_name}';") == "1"
    ver_after = await api.post("/api/v1/credentials/openai/verify", headers=headers)
    assert ver_after.status_code == 200
    assert ver_after.json()["status"] == "valid"

    # Two concurrent *first* saves (no row yet): the advisory lock must stop both from
    # creating a Vault secret, which would orphan one (research R3).
    gemini_secret = secret_name.replace(":openai", ":gemini")
    g1, g2 = await asyncio.gather(
        api.put("/api/v1/credentials/gemini", headers=headers, json={"api_key": k_c1}),
        api.put("/api/v1/credentials/gemini", headers=headers, json={"api_key": k_c2}),
    )
    assert (g1.status_code, g2.status_code) == (200, 200)
    gemini_count = f"select count(*) from vault.secrets where name = '{gemini_secret}';"
    assert _query_vault(gemini_count) == "1"

    # Slow stored key + verify_timeout_s=1 -> POST verify returns 502 provider.timeout, details={}
    # User B, because user A has used this minute's 10 key checks.
    headers_b = {"Authorization": f"Bearer {user_b.token}"}
    slow_key = "fake-" + "slow-" + "0" * 11 + "5"
    slow_settings = integration_settings.model_copy(update={"verify_timeout_s": 1.0})
    slow_app = create_app(slow_settings)
    async with (
        slow_app.router.lifespan_context(slow_app),
        httpx.AsyncClient(
            transport=ASGITransport(app=slow_app),
            base_url="http://test",
        ) as slow_client,
    ):
        # Save via normal client first (3s sleep passes with 8s timeout),
        # then re-verify under 1s timeout.
        r_slow_save = await api.put(
            "/api/v1/credentials/openai",
            headers=headers_b,
            json={"api_key": slow_key},
        )
        assert r_slow_save.status_code == 200
        ver_timeout = await slow_client.post("/api/v1/credentials/openai/verify", headers=headers_b)
        assert ver_timeout.status_code == 502
        err_body = ver_timeout.json()["error"]
        assert err_body["code"] == "provider.timeout"
        assert err_body["details"] == {}

    # DELETE -> 204 and secret removed; second DELETE -> 404 credentials.not_found
    del_1 = await api.delete("/api/v1/credentials/openai", headers=headers)
    assert del_1.status_code == 204
    assert _query_vault(f"select count(*) from vault.secrets where name = '{secret_name}';") == "0"

    del_2 = await api.delete("/api/v1/credentials/openai", headers=headers)
    assert del_2.status_code == 404
    assert del_2.json()["error"]["code"] == "credentials.not_found"


async def test_slow_check_of_a_replaced_key_does_not_overwrite_its_replacement(
    api: httpx.AsyncClient,
    create_user: Callable[..., Awaitable[TestUser]],
) -> None:
    """A verification result lands only on the key revision it checked."""
    user = await create_user()
    headers = {"Authorization": f"Bearer {user.token}"}
    slow_key = "fake-" + "slow-" + "0" * 13 + "1"  # passes after 3 s
    invalid_key = "fake-" + "invalid-" + "0" * 10 + "2"

    async def replace_meanwhile() -> httpx.Response:
        await asyncio.sleep(0.5)
        return await api.put(
            "/api/v1/credentials/openai", headers=headers, json={"api_key": invalid_key}
        )

    slow_resp, replace_resp = await asyncio.gather(
        api.put("/api/v1/credentials/openai", headers=headers, json={"api_key": slow_key}),
        replace_meanwhile(),
    )

    # Each response describes the key it checked.
    assert slow_resp.status_code == 200
    assert slow_resp.json()["status"] == "valid"
    assert slow_resp.json()["key_hint"] == "…0001"
    assert replace_resp.json()["status"] == "invalid"

    # The stored state belongs to the replacement, not the slower, older check.
    listing = await api.get("/api/v1/credentials", headers=headers)
    openai = next(i for i in listing.json()["items"] if i["provider"] == "openai")
    assert openai["status"] == "invalid"
    assert openai["key_hint"] == "…0002"


async def test_eleventh_key_check_in_a_minute_is_refused_for_that_user_only(
    api: httpx.AsyncClient,
    user_a: TestUser,
    user_b: TestUser,
) -> None:
    async def save(user: TestUser) -> httpx.Response:
        return await api.put(
            "/api/v1/credentials/openai",
            headers={"Authorization": f"Bearer {user.token}"},
            json={"api_key": "fake-" + "valid-" + "0" * 12},
        )

    statuses = [(await save(user_a)).status_code for _ in range(5)]
    statuses += [r.status_code for r in await asyncio.gather(*(save(user_a) for _ in range(10)))]
    assert statuses.count(200) == 10
    assert statuses.count(429) == 5

    refused = await save(user_a)
    assert refused.json()["error"]["code"] == "rate_limited.per_minute"
    assert 1 <= int(refused.headers["Retry-After"]) <= 60
    assert (await save(user_b)).status_code == 200
