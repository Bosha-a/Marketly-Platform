"""Integration tests for POST /api/v1/generations/{id}/cancel (T037)."""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import uuid4

import httpx
import pytest
from httpx import ASGITransport
from pydantic import SecretStr

from app.config import Settings
from app.db.user_db import user_db_for
from app.main import create_app
from tests.integration.conftest import TestUser
from tests.support.generations import (
    RecorderState,
    install_recording_adapter,
    wait_terminal,
)

pytestmark = pytest.mark.anyio


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _create_kit(api: httpx.AsyncClient, user: TestUser) -> str:
    res = await api.post(
        "/api/v1/brand-kits",
        headers=_auth(user.token),
        json={
            "name": f"Cancel Kit {uuid4().hex[:6]}",
            "colors": [{"hex": "#112233", "role": "primary"}],
            "fonts": {
                "heading": {"family": "Inter", "fallback": "sans-serif"},
                "body": {"family": "Inter", "fallback": "sans-serif"},
            },
        },
    )
    assert res.status_code == 201
    return str(res.json()["id"])


async def _save_key(api: httpx.AsyncClient, user: TestUser, key_prefix: str = "fake-ok") -> None:
    res = await api.put(
        "/api/v1/credentials/gemini",
        headers=_auth(user.token),
        json={"api_key": f"{key_prefix}-{uuid4().hex}"},
    )
    assert res.status_code == 200


def _gen_body(kit_id: str) -> dict[str, Any]:
    return {
        "brand_kit_id": kit_id,
        "platform": "instagram",
        "provider": "gemini",
        "text_model": "fake-text-gemini",
        "image_model": "fake-image-gemini",
        "brief": "Cancel test campaign brief for espresso roast.",
        "goal": "awareness",
        "call_to_action": None,
        "include_hashtags": True,
        "output": "caption_and_image",
        "logo_overlay": None,
    }


async def test_cancel_queued(
    integration_settings: Settings,
    user_a: TestUser,
) -> None:
    caption_gate = asyncio.Event()
    app = create_app(integration_settings)
    install_recording_adapter(app, state=RecorderState(on_caption=lambda _r: caption_gate.wait()))

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        kit_id = await _create_kit(client, user_a)
        await _save_key(client, user_a, "fake-ok")

        # Cancel right after 202 before yielding control to the background task.
        post_res = await client.post(
            "/api/v1/generations",
            headers=_auth(user_a.token),
            json=_gen_body(kit_id),
        )
        assert post_res.status_code == 202
        gen_id = post_res.json()["id"]

        cancel_res = await client.post(
            f"/api/v1/generations/{gen_id}/cancel",
            headers=_auth(user_a.token),
        )
        assert cancel_res.status_code == 200
        canceled = cancel_res.json()
        assert canceled["status"] == "canceled"
        assert canceled["stage"] is None
        caption_gate.set()


async def test_cancel_during_caption(
    integration_settings: Settings,
    user_a: TestUser,
) -> None:
    app = create_app(integration_settings)
    recorder = install_recording_adapter(app)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        kit_id = await _create_kit(client, user_a)
        await _save_key(client, user_a, "fake-slow")
        recorder.calls.clear()

        post_res = await client.post(
            "/api/v1/generations",
            headers=_auth(user_a.token),
            json=_gen_body(kit_id),
        )
        assert post_res.status_code == 202
        gen_id = post_res.json()["id"]

        for _ in range(50):
            poll = (
                await client.get(f"/api/v1/generations/{gen_id}", headers=_auth(user_a.token))
            ).json()
            if poll["status"] == "running" and poll["stage"] == "caption":
                break
            await asyncio.sleep(0.05)

        cancel_res = await client.post(
            f"/api/v1/generations/{gen_id}/cancel",
            headers=_auth(user_a.token),
        )
        assert cancel_res.status_code == 200
        assert cancel_res.json()["status"] == "canceled"

        await asyncio.sleep(0.1)
        assert all(c.method != "generate_image" for c in recorder.calls)

        db = user_db_for(user_a.id, SecretStr(user_a.token), integration_settings)
        try:
            items = (
                await db.table("content_items").select("id").eq("generation_id", gen_id).execute()
            ).data
            assert items == []
        finally:
            await db.aclose()


async def test_cancel_during_image_discards_result(
    integration_settings: Settings,
    user_a: TestUser,
) -> None:
    image_entered = asyncio.Event()
    release_image = asyncio.Event()

    async def _hold_image(_req: Any) -> None:
        image_entered.set()
        await release_image.wait()

    app = create_app(integration_settings)
    install_recording_adapter(app, state=RecorderState(on_image=_hold_image))

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        kit_id = await _create_kit(client, user_a)
        await _save_key(client, user_a, "fake-ok")

        post_res = await client.post(
            "/api/v1/generations",
            headers=_auth(user_a.token),
            json=_gen_body(kit_id),
        )
        assert post_res.status_code == 202
        gen_id = post_res.json()["id"]

        await asyncio.wait_for(image_entered.wait(), timeout=5.0)
        cancel_res = await client.post(
            f"/api/v1/generations/{gen_id}/cancel",
            headers=_auth(user_a.token),
        )
        assert cancel_res.status_code == 200
        assert cancel_res.json()["status"] == "canceled"

        release_image.set()
        await asyncio.sleep(0.2)

        db = user_db_for(user_a.id, SecretStr(user_a.token), integration_settings)
        try:
            gen_row = (await db.table("generations").select("*").eq("id", gen_id).execute()).data[0]
            assert gen_row["status"] == "canceled"
            items = (
                await db.table("content_items").select("id").eq("generation_id", gen_id).execute()
            ).data
            assert items == []
            objects = await db.storage.from_("generated-images").list(f"{user_a.id}/{gen_id}")
            assert [obj for obj in objects if obj.get("id")] == []
        finally:
            await db.aclose()


async def test_cancel_finished_409(api: httpx.AsyncClient, user_a: TestUser) -> None:
    kit_id = await _create_kit(api, user_a)
    await _save_key(api, user_a, "fake-ok")

    post_res = await api.post(
        "/api/v1/generations",
        headers=_auth(user_a.token),
        json=_gen_body(kit_id),
    )
    gen_id = post_res.json()["id"]
    final = await wait_terminal(api, user_a.token, gen_id)
    assert final["status"] == "succeeded"

    cancel_res = await api.post(
        f"/api/v1/generations/{gen_id}/cancel",
        headers=_auth(user_a.token),
    )
    assert cancel_res.status_code == 409
    assert cancel_res.json()["error"]["code"] == "generation.not_cancelable"
    assert cancel_res.json()["error"]["message"] == "This generation has already finished."


async def test_cancel_other_user_404(
    api: httpx.AsyncClient,
    user_a: TestUser,
    user_b: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)
    await _save_key(api, user_a, "fake-ok")

    post_res = await api.post(
        "/api/v1/generations",
        headers=_auth(user_a.token),
        json=_gen_body(kit_id),
    )
    gen_id = post_res.json()["id"]
    await wait_terminal(api, user_a.token, gen_id)

    other = await api.post(
        f"/api/v1/generations/{gen_id}/cancel",
        headers=_auth(user_b.token),
    )
    assert other.status_code == 404
    assert other.json()["error"]["code"] == "generation.not_found"
