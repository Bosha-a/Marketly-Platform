"""Integration tests for POST /api/v1/content/{id}/regenerate and versions (T013–T028)."""

from __future__ import annotations

import asyncio
import io
import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import asyncpg
import httpx
import jwt
import pytest
from httpx import ASGITransport
from PIL import Image
from pydantic import SecretStr

from app.config import Settings
from app.db.user_db import user_db_for
from app.main import create_app
from app.providers.base import CaptionResult, ImageResult
from app.providers.errors import ProviderError
from tests.integration.conftest import TestUser
from tests.support.content import seed_regeneration_chain
from tests.support.generations import wait_terminal

pytestmark = pytest.mark.anyio


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (64, 64), (30, 60, 90, 255)).save(buf, format="PNG")
    return buf.getvalue()


_PNG = _png_bytes()


class _CountingFakeAdapter:
    def __init__(
        self,
        *,
        on_caption: Any = None,
        image_error: ProviderError | None = None,
    ) -> None:
        self.caption_calls = 0
        self.image_calls = 0
        self._on_caption = on_caption
        self._image_error = image_error

    async def generate_caption(self, *_args: Any, **_kwargs: Any) -> CaptionResult:
        self.caption_calls += 1
        if self._on_caption is not None:
            await self._on_caption()
        return CaptionResult(
            text=json.dumps(
                {
                    "caption": f"Regenerated caption #{self.caption_calls}",
                    "hashtags": ["fresh"],
                }
            )
        )

    async def generate_image(self, *_args: Any, **_kwargs: Any) -> ImageResult:
        self.image_calls += 1
        if self._image_error is not None:
            raise self._image_error
        return ImageResult(data=_PNG, mime_type="image/png")


async def _create_kit(api: httpx.AsyncClient, token: str, name: str | None = None) -> str:
    res = await api.post(
        "/api/v1/brand-kits",
        headers=_auth(token),
        json={
            "name": name or f"Regen Kit {uuid4().hex[:6]}",
            "colors": [{"hex": "#112233", "role": "primary"}],
            "fonts": {
                "heading": {"family": "Inter", "fallback": "sans-serif"},
                "body": {"family": "Inter", "fallback": "sans-serif"},
            },
        },
    )
    assert res.status_code == 201
    return str(res.json()["id"])


async def _add_gemini_key(api: httpx.AsyncClient, token: str) -> None:
    res = await api.put(
        "/api/v1/credentials/gemini",
        headers=_auth(token),
        json={"api_key": f"fake-ok-{uuid4().hex}"},
    )
    assert res.status_code == 200


async def _fetch_raw_item(settings: Settings, user: TestUser, content_id: str) -> dict[str, Any]:
    db = user_db_for(user.id, SecretStr(user.token), settings)
    try:
        res = await db.table("content_items").select("*").eq("id", content_id).execute()
        rows = res.data
        assert isinstance(rows, list) and isinstance(rows[0], dict)
        return dict(rows[0])
    finally:
        await db.aclose()


async def test_scenario_14_token_under_360s_401(
    integration_settings: Settings,
    user_a: TestUser,
) -> None:
    chain = await seed_regeneration_chain(user_a, 1, settings=integration_settings)
    src_id = str(chain[0]["id"])
    local_jwt_secret = "super-secret-jwt-token-with-at-least-32-characters-long"
    hs_settings = integration_settings.model_copy(
        update={
            "jwt_mode": "hs256",
            "supabase_jwt_secret": SecretStr(local_jwt_secret),
        }
    )
    short_app = create_app(hs_settings)
    now = datetime.now(UTC)
    short_token = jwt.encode(
        {
            "sub": str(user_a.id),
            "email": user_a.email,
            "aud": "authenticated",
            "iss": f"{str(integration_settings.supabase_url).rstrip('/')}/auth/v1",
            "role": "authenticated",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(seconds=300)).timestamp()),
        },
        local_jwt_secret,
        algorithm="HS256",
    )
    async with (
        short_app.router.lifespan_context(short_app),
        httpx.AsyncClient(transport=ASGITransport(app=short_app), base_url="http://test") as client,
    ):
        res = await client.post(
            f"/api/v1/content/{src_id}/regenerate",
            headers=_auth(short_token),
            json={
                "scope": "caption",
                "brand_kit_id": str(uuid4()),
                "provider": "gemini",
                "text_model": "fake-text-gemini",
                "image_model": None,
                "logo_overlay": None,
            },
        )
        assert res.status_code == 401
        assert res.json()["error"]["code"] == "auth.token_expired"


@asynccontextmanager
async def _app_client(
    settings: Settings,
    adapter_factory: Any = None,
) -> Any:
    app = create_app(settings)
    if adapter_factory is not None:
        app.state.adapter_factory = adapter_factory
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        yield app, client


async def test_scenarios_1_2_3_8_9_10_11_14(
    integration_settings: Settings,
    user_a: TestUser,
    user_b: TestUser,
) -> None:
    async with _app_client(integration_settings) as (app, api):
        kit_id = await _create_kit(api, user_a.token)
        await _add_gemini_key(api, user_a.token)

        kit_detail = (
            await api.get(f"/api/v1/brand-kits/{kit_id}", headers=_auth(user_a.token))
        ).json()
        chain = await seed_regeneration_chain(
            user_a,
            1,
            kit={
                "id": kit_id,
                "name": kit_detail["name"],
                "colors": kit_detail["colors"],
                "fonts": kit_detail["fonts"],
                "logo_kinds": [],
                "_persisted": True,
            },
            settings=integration_settings,
        )
        source = chain[0]
        src_id = str(source["id"])

        # Scenario 2: GET detail includes regeneration defaults matching source generation.
        detail_res = await api.get(f"/api/v1/content/{src_id}", headers=_auth(user_a.token))
        assert detail_res.status_code == 200
        detail = detail_res.json()
        assert detail["regeneration"] == {
            "brand_kit_id": kit_id,
            "brand_kit_name": kit_detail["name"],
            "provider": "gemini",
            "text_model": "fake-text-gemini",
            "image_model": "fake-image-gemini",
            "logo_overlay": None,
            "image_retry_available": False,
        }

        # Scenario 1: scope=caption keeps source image & leaves source row identical (SC-001).
        before = await _fetch_raw_item(integration_settings, user_a, src_id)
        adapter = _CountingFakeAdapter()
        app.state.adapter_factory = lambda *_a, **_kw: adapter

        idem_key = f"regen-cap-{uuid4().hex[:12]}"
        body = {
            "scope": "caption",
            "brand_kit_id": kit_id,
            "provider": "gemini",
            "text_model": "fake-text-gemini",
            "image_model": None,
            "logo_overlay": None,
        }
        r1 = await api.post(
            f"/api/v1/content/{src_id}/regenerate",
            headers={**_auth(user_a.token), "Idempotency-Key": idem_key},
            json=body,
        )
        assert r1.status_code == 202
        assert r1.headers["Location"] == f"/api/v1/generations/{r1.json()['id']}"
        assert "Idempotent-Replayed" not in r1.headers
        final1 = await wait_terminal(api, user_a.token, r1.json()["id"])
        assert final1["status"] == "succeeded"
        new_cap_id = final1["content_id"]
        assert new_cap_id is not None and new_cap_id != src_id
        assert adapter.caption_calls == 1
        assert adapter.image_calls == 0

        after = await _fetch_raw_item(integration_settings, user_a, src_id)
        assert after == before
        new_cap_raw = await _fetch_raw_item(integration_settings, user_a, new_cap_id)
        assert new_cap_raw["image_path"] == before["image_path"]
        assert new_cap_raw["source_content_id"] == src_id
        assert new_cap_raw["caption"] != before["caption"]

        # Scenario 8: same key and body replays without creating a second generation.
        r2 = await api.post(
            f"/api/v1/content/{src_id}/regenerate",
            headers={**_auth(user_a.token), "Idempotency-Key": idem_key},
            json=body,
        )
        assert r2.status_code == 202
        assert r2.headers.get("Idempotent-Replayed") == "true"
        assert r2.json()["id"] == r1.json()["id"]

        # Scenario 3: regenerate scope=image skips caption step, keeps caption & original_caption.
        img_adapter = _CountingFakeAdapter()
        app.state.adapter_factory = lambda *_a, **_kw: img_adapter
        r3 = await api.post(
            f"/api/v1/content/{src_id}/regenerate",
            headers=_auth(user_a.token),
            json={
                "scope": "image",
                "brand_kit_id": kit_id,
                "provider": "gemini",
                "text_model": "fake-text-gemini",
                "image_model": "fake-image-gemini",
                "logo_overlay": None,
            },
        )
        assert r3.status_code == 202
        final3 = await wait_terminal(api, user_a.token, r3.json()["id"])
        assert final3["status"] == "succeeded"
        assert img_adapter.caption_calls == 0
        assert img_adapter.image_calls == 1
        new_img_raw = await _fetch_raw_item(integration_settings, user_a, final3["content_id"])
        assert new_img_raw["caption"] == before["caption"]
        assert new_img_raw["original_caption"] == before["original_caption"]
        assert new_img_raw["image_path"] != before["image_path"]
        assert new_img_raw["source_content_id"] == src_id

        # Scenario 9: unknown/disabled image model -> 422 model.*.
        r9 = await api.post(
            f"/api/v1/content/{src_id}/regenerate",
            headers=_auth(user_a.token),
            json={
                "scope": "image",
                "brand_kit_id": kit_id,
                "provider": "gemini",
                "text_model": "fake-text-gemini",
                "image_model": "nonexistent-image-model",
                "logo_overlay": None,
            },
        )
        assert r9.status_code == 422
        assert r9.json()["error"]["code"].startswith("model.")

        # Scenario 10: caption scope with image_model -> 422 validation.failed.
        r10 = await api.post(
            f"/api/v1/content/{src_id}/regenerate",
            headers=_auth(user_a.token),
            json={
                "scope": "caption",
                "brand_kit_id": kit_id,
                "provider": "gemini",
                "text_model": "fake-text-gemini",
                "image_model": "fake-image-gemini",
                "logo_overlay": None,
            },
        )
        assert r10.status_code == 422
        assert r10.json()["error"]["code"] == "validation.failed"

        # Scenario 11: user B regenerating user A's item -> 404 content.not_found.
        r11 = await api.post(
            f"/api/v1/content/{src_id}/regenerate",
            headers=_auth(user_b.token),
            json={
                "scope": "caption",
                "brand_kit_id": kit_id,
                "provider": "gemini",
                "text_model": "fake-text-gemini",
                "image_model": None,
                "logo_overlay": None,
            },
        )
        assert r11.status_code == 404
        assert r11.json()["error"]["code"] == "content.not_found"


async def test_scenario_12_source_deleted_mid_run(
    integration_settings: Settings,
    user_a: TestUser,
) -> None:
    started = asyncio.Event()
    proceed = asyncio.Event()

    async def _gate() -> None:
        started.set()
        await proceed.wait()

    async with _app_client(
        integration_settings,
        adapter_factory=lambda *_a, **_kw: _CountingFakeAdapter(on_caption=_gate),
    ) as (_app, api):
        kit_id = await _create_kit(api, user_a.token)
        await _add_gemini_key(api, user_a.token)
        kit_detail = (
            await api.get(f"/api/v1/brand-kits/{kit_id}", headers=_auth(user_a.token))
        ).json()
        src = (
            await seed_regeneration_chain(
                user_a,
                1,
                kit={
                    "id": kit_id,
                    "name": kit_detail["name"],
                    "colors": kit_detail["colors"],
                    "fonts": kit_detail["fonts"],
                    "logo_kinds": [],
                    "_persisted": True,
                },
                settings=integration_settings,
            )
        )[0]
        src_id = str(src["id"])

        resp = await api.post(
            f"/api/v1/content/{src_id}/regenerate",
            headers=_auth(user_a.token),
            json={
                "scope": "caption",
                "brand_kit_id": kit_id,
                "provider": "gemini",
                "text_model": "fake-text-gemini",
                "image_model": None,
                "logo_overlay": None,
            },
        )
        assert resp.status_code == 202
        await asyncio.wait_for(started.wait(), timeout=10.0)
        del_res = await api.delete(f"/api/v1/content/{src_id}", headers=_auth(user_a.token))
        assert del_res.status_code == 204
        proceed.set()

        final = await wait_terminal(api, user_a.token, resp.json()["id"])
        assert final["status"] == "failed"
        assert final["error"]["code"] == "content.source_deleted"
        assert final["content_id"] is None


async def test_scenarios_4_and_13_partial_retry_and_image_error(
    integration_settings: Settings,
    user_a: TestUser,
) -> None:
    async with _app_client(integration_settings) as (app, api):
        kit_id = await _create_kit(api, user_a.token)
        await _add_gemini_key(api, user_a.token)
        kit_detail = (
            await api.get(f"/api/v1/brand-kits/{kit_id}", headers=_auth(user_a.token))
        ).json()
        kit_arg = {
            "id": kit_id,
            "name": kit_detail["name"],
            "colors": kit_detail["colors"],
            "fonts": kit_detail["fonts"],
            "logo_kinds": [],
            "_persisted": True,
        }
        full = (
            await seed_regeneration_chain(
                user_a, 1, partial=False, kit=kit_arg, settings=integration_settings
            )
        )[0]
        partial = (
            await seed_regeneration_chain(
                user_a, 1, partial=True, kit=kit_arg, settings=integration_settings
            )
        )[0]

        full_detail = (
            await api.get(f"/api/v1/content/{full['id']}", headers=_auth(user_a.token))
        ).json()
        partial_detail = (
            await api.get(f"/api/v1/content/{partial['id']}", headers=_auth(user_a.token))
        ).json()
        assert full_detail["regeneration"]["image_retry_available"] is False
        assert partial_detail["regeneration"]["image_retry_available"] is True

        # Scenario 4: retry image skips caption (0 calls) and creates a new version.
        adapter = _CountingFakeAdapter()
        app.state.adapter_factory = lambda *_a, **_kw: adapter
        r4 = await api.post(
            f"/api/v1/content/{partial['id']}/regenerate",
            headers=_auth(user_a.token),
            json={
                "scope": "image",
                "brand_kit_id": kit_id,
                "provider": "gemini",
                "text_model": "fake-text-gemini",
                "image_model": "fake-image-gemini",
                "logo_overlay": None,
            },
        )
        assert r4.status_code == 202
        final4 = await wait_terminal(api, user_a.token, r4.json()["id"])
        assert final4["status"] == "succeeded"
        assert adapter.caption_calls == 0
        assert adapter.image_calls == 1
        assert final4["content_id"] != str(partial["id"])

        # Scenario 13: image-only with image provider error -> failed, no new item.
        fail_adapter = _CountingFakeAdapter(
            image_error=ProviderError("provider.content_blocked", detail="blocked")
        )
        app.state.adapter_factory = lambda *_a, **_kw: fail_adapter
        r13 = await api.post(
            f"/api/v1/content/{partial['id']}/regenerate",
            headers=_auth(user_a.token),
            json={
                "scope": "image",
                "brand_kit_id": kit_id,
                "provider": "gemini",
                "text_model": "fake-text-gemini",
                "image_model": "fake-image-gemini",
                "logo_overlay": None,
            },
        )
        assert r13.status_code == 202
        final13 = await wait_terminal(api, user_a.token, r13.json()["id"])
        assert final13["status"] == "failed"
        assert final13["content_id"] is None
        assert fail_adapter.caption_calls == 0


async def test_scenario_5_deleted_kit(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a.token)
    kit_detail = (await api.get(f"/api/v1/brand-kits/{kit_id}", headers=_auth(user_a.token))).json()
    src = (
        await seed_regeneration_chain(
            user_a,
            1,
            kit={
                "id": kit_id,
                "name": kit_detail["name"],
                "colors": kit_detail["colors"],
                "fonts": kit_detail["fonts"],
                "logo_kinds": [],
                "_persisted": True,
            },
            settings=integration_settings,
        )
    )[0]
    src_id = str(src["id"])

    del_res = await api.delete(f"/api/v1/brand-kits/{kit_id}", headers=_auth(user_a.token))
    assert del_res.status_code == 204

    detail = (await api.get(f"/api/v1/content/{src_id}", headers=_auth(user_a.token))).json()
    assert detail["regeneration"]["brand_kit_id"] is None
    assert detail["regeneration"]["brand_kit_name"] == kit_detail["name"]

    missing_kit_res = await api.post(
        f"/api/v1/content/{src_id}/regenerate",
        headers=_auth(user_a.token),
        json={
            "scope": "caption",
            "provider": "gemini",
            "text_model": "fake-text-gemini",
            "image_model": None,
            "logo_overlay": None,
        },
    )
    assert missing_kit_res.status_code == 422

    deleted_kit_res = await api.post(
        f"/api/v1/content/{src_id}/regenerate",
        headers=_auth(user_a.token),
        json={
            "scope": "caption",
            "brand_kit_id": kit_id,
            "provider": "gemini",
            "text_model": "fake-text-gemini",
            "image_model": None,
            "logo_overlay": None,
        },
    )
    assert deleted_kit_res.status_code == 404
    assert deleted_kit_res.json()["error"]["code"] == "brand_kit.not_found"


async def test_scenarios_6_and_7_version_chain_and_middle_delete(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    chain = await seed_regeneration_chain(user_a, 3, settings=integration_settings)
    ids = [str(item["id"]) for item in chain]

    # Scenario 6: each of the 3 versions lists all 3 in order.
    for item_id in ids:
        detail = (await api.get(f"/api/v1/content/{item_id}", headers=_auth(user_a.token))).json()
        assert [v["id"] for v in detail["versions"]] == ids
        assert [v["source_content_id"] for v in detail["versions"]] == [None, ids[0], ids[1]]

    # Scenario 7: deleting middle leaves 1st and 3rd in one group.
    del_res = await api.delete(f"/api/v1/content/{ids[1]}", headers=_auth(user_a.token))
    assert del_res.status_code == 204
    first_detail = (await api.get(f"/api/v1/content/{ids[0]}", headers=_auth(user_a.token))).json()
    assert [v["id"] for v in first_detail["versions"]] == [ids[0], ids[2]]
    assert UUID(first_detail["versions"][0]["id"]) == UUID(ids[0])


async def test_deleting_the_source_while_its_version_is_saved_does_not_deadlock(
    integration_settings: Settings,
    user_a: TestUser,
) -> None:
    """The save waits for the delete before locking anything the delete needs."""
    async with _app_client(integration_settings) as (_app, api):
        kit_id = await _create_kit(api, user_a.token)
        kit = (await api.get(f"/api/v1/brand-kits/{kit_id}", headers=_auth(user_a.token))).json()
    [src] = await seed_regeneration_chain(
        user_a,
        1,
        kit={
            "id": kit_id,
            "name": kit["name"],
            "colors": kit["colors"],
            "fonts": kit["fonts"],
            "logo_kinds": [],
            "_persisted": True,
        },
        settings=integration_settings,
    )
    src_id = UUID(str(src["id"]))
    gen_id = uuid4()
    dsn = str(integration_settings.database_url.get_secret_value())
    deleter = await asyncpg.connect(dsn)
    saver = await asyncpg.connect(dsn)
    save: asyncio.Task[Any] | None = None
    try:
        await deleter.execute(
            """
            insert into public.generations (
              id, user_id, brand_kit_id, brand_kit_snapshot, platform, provider, text_model,
              brief, goal, include_hashtags, output, prompt_version, status,
              source_content_id, regenerate_scope
            )
            select $1, user_id, brand_kit_id, brand_kit_snapshot, platform, provider, text_model,
              brief, goal, include_hashtags, 'caption', prompt_version, 'queued', $2, 'caption'
            from public.generations
            where id = (select generation_id from public.content_items where id = $2)
            """,
            gen_id,
            src_id,
        )
        await saver.execute(
            "select set_config('request.jwt.claims', $1, false)",
            json.dumps({"sub": str(user_a.id), "role": "authenticated"}),
        )
        await saver.execute("set role authenticated")

        # DELETE locks the post first and only then clears the generation's link to it.
        # Taking the row lock separately holds it between those two steps.
        tx = deleter.transaction()
        await tx.start()
        await deleter.execute("select 1 from public.content_items where id = $1 for update", src_id)
        save = asyncio.create_task(
            saver.fetchval(
                "select public.finish_generation($1, 'succeeded', null, $2::jsonb)",
                gen_id,
                json.dumps(
                    {
                        "id": str(uuid4()),
                        "source_content_id": str(src_id),
                        "caption": "New",
                        "original_caption": "New",
                    }
                ),
            )
        )
        await asyncio.sleep(0.5)
        assert not save.done()
        await deleter.execute("delete from public.content_items where id = $1", src_id)
        await tx.commit()

        # The runner reports this error as content.source_deleted.
        with pytest.raises(asyncpg.ForeignKeyViolationError):
            await asyncio.wait_for(save, timeout=10)
    finally:
        if save is not None and not save.done():
            save.cancel()
        await deleter.close()
        await saver.close()
