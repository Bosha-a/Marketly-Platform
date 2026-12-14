"""Integration tests for the logo overlay (feature 011, US2) against the local Supabase stack."""

from __future__ import annotations

import asyncio
from io import BytesIO
from typing import Any
from uuid import uuid4

import httpx
import pytest
from httpx import ASGITransport
from PIL import Image
from pydantic import SecretStr

from app.config import Settings
from app.db.user_db import user_db_for
from app.main import create_app
from tests.integration.conftest import TestUser
from tests.support.generations import RecorderState, install_recording_adapter, wait_terminal

pytestmark = pytest.mark.anyio

SIZES = {"instagram": (1080, 1350), "facebook": (1080, 1080), "linkedin": (1200, 627)}


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _png(color: tuple[int, int, int, int], size: tuple[int, int] = (200, 200)) -> bytes:
    buf = BytesIO()
    Image.new("RGBA", size, color).save(buf, format="PNG")
    return buf.getvalue()


async def _create_kit(api: httpx.AsyncClient, user: TestUser) -> str:
    res = await api.post(
        "/api/v1/brand-kits",
        headers=_auth(user.token),
        json={
            "name": f"Overlay Kit {uuid4().hex[:6]}",
            "colors": [{"hex": "#112233", "role": "primary"}],
            "fonts": {
                "heading": {"family": "Inter", "fallback": "sans-serif"},
                "body": {"family": "Inter", "fallback": "sans-serif"},
            },
        },
    )
    assert res.status_code == 201
    return str(res.json()["id"])


async def _upload_logo(
    api: httpx.AsyncClient,
    user: TestUser,
    kit_id: str,
    color: tuple[int, int, int, int] = (255, 0, 0, 255),
) -> None:
    res = await api.put(
        f"/api/v1/brand-kits/{kit_id}/logos/primary",
        headers=_auth(user.token),
        files={"file": ("primary.png", _png(color), "image/png")},
    )
    assert res.status_code in (200, 201), res.text


async def _save_key(api: httpx.AsyncClient, user: TestUser) -> None:
    res = await api.put(
        "/api/v1/credentials/gemini",
        headers=_auth(user.token),
        json={"api_key": f"fake-ok-{uuid4().hex}"},
    )
    assert res.status_code == 200


def _body(kit_id: str, platform: str = "instagram", **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "brand_kit_id": kit_id,
        "platform": platform,
        "provider": "gemini",
        "text_model": "fake-text-gemini",
        "image_model": "fake-image-gemini",
        "brief": "Autumn pastry box launch for our neighborhood bakery.",
        "goal": "promotion",
        "call_to_action": "Pre-order now",
        "include_hashtags": True,
        "output": "caption_and_image",
        "logo_overlay": None,
    }
    body.update(overrides)
    return body


async def _stored_png(settings: Settings, user: TestUser, content_id: str) -> Image.Image:
    db = user_db_for(user.id, SecretStr(user.token), settings)
    try:
        rows = (
            await db.table("content_items").select("image_path").eq("id", content_id).execute()
        ).data
        data = await db.storage.from_("generated-images").download(rows[0]["image_path"])
    finally:
        await db.aclose()
    with Image.open(BytesIO(data)) as opened:
        return opened.convert("RGB")


def _is_red(pixel: Any) -> bool:
    r, g, b = pixel[:3]
    return r > 200 and g < 60 and b < 60


def _corner_points(width: int, height: int) -> dict[str, tuple[int, int]]:
    margin = round(0.04 * width)
    inset = margin + 5
    return {
        "top_left": (inset, inset),
        "top_right": (width - inset, inset),
        "bottom_left": (inset, height - inset),
        "bottom_right": (width - inset, height - inset),
    }


@pytest.mark.parametrize("platform", list(SIZES))
async def test_logo_placed_bottom_right_on_each_platform_sc002(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
    platform: str,
) -> None:
    kit_id = await _create_kit(api, user_a)
    await _upload_logo(api, user_a, kit_id)
    await _save_key(api, user_a)
    overlay = {"logo": "primary", "position": "bottom_right"}

    res = await api.post(
        "/api/v1/generations",
        headers=_auth(user_a.token),
        json=_body(kit_id, platform, logo_overlay=overlay),
    )
    assert res.status_code == 202, res.text
    final = await wait_terminal(api, user_a.token, res.json()["id"])
    assert final["status"] == "succeeded"

    image = await _stored_png(integration_settings, user_a, final["content_id"])
    width, height = SIZES[platform]
    assert image.size == (width, height)
    points = _corner_points(width, height)
    assert _is_red(image.getpixel(points["bottom_right"]))
    for corner in ("top_left", "top_right", "bottom_left"):
        assert not _is_red(image.getpixel(points[corner])), corner

    detail = (
        await api.get(f"/api/v1/content/{final['content_id']}", headers=_auth(user_a.token))
    ).json()
    assert detail["logo_overlay"] == overlay


async def test_no_overlay_leaves_corners_untouched_and_detail_null(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)
    await _upload_logo(api, user_a, kit_id)
    await _save_key(api, user_a)

    res = await api.post("/api/v1/generations", headers=_auth(user_a.token), json=_body(kit_id))
    final = await wait_terminal(api, user_a.token, res.json()["id"])
    assert final["status"] == "succeeded"

    image = await _stored_png(integration_settings, user_a, final["content_id"])
    for point in _corner_points(*image.size).values():
        assert not _is_red(image.getpixel(point))
    detail = (
        await api.get(f"/api/v1/content/{final['content_id']}", headers=_auth(user_a.token))
    ).json()
    assert detail["logo_overlay"] is None


@pytest.mark.parametrize("change", ["deleted", "replaced"])
async def test_logo_changed_mid_job_saves_caption_without_an_image_call(
    integration_settings: Settings,
    user_a: TestUser,
    change: str,
) -> None:
    caption_entered = asyncio.Event()
    release_caption = asyncio.Event()

    async def _hold_caption(_req: Any) -> None:
        caption_entered.set()
        await release_caption.wait()

    app = create_app(integration_settings)
    recorder = install_recording_adapter(app, state=RecorderState(on_caption=_hold_caption))

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        kit_id = await _create_kit(client, user_a)
        await _upload_logo(client, user_a, kit_id)
        await _save_key(client, user_a)
        recorder.calls.clear()

        res = await client.post(
            "/api/v1/generations",
            headers=_auth(user_a.token),
            json=_body(kit_id, logo_overlay={"logo": "primary", "position": "top_left"}),
        )
        assert res.status_code == 202, res.text

        await asyncio.wait_for(caption_entered.wait(), timeout=5.0)
        if change == "deleted":
            del_res = await client.delete(
                f"/api/v1/brand-kits/{kit_id}/logos/primary", headers=_auth(user_a.token)
            )
            assert del_res.status_code == 204
        else:
            await _upload_logo(client, user_a, kit_id, color=(0, 0, 255, 255))
        release_caption.set()

        final = await wait_terminal(client, user_a.token, res.json()["id"])
        assert final["status"] == "partially_succeeded"
        assert final["error"]["code"] == "brand_kit.logo_missing"
        assert final["error"]["details"] == {"logo": "primary"}
        assert final["content_id"] is not None
        assert "generate_image" not in [c.method for c in recorder.calls]

        detail = (
            await client.get(f"/api/v1/content/{final['content_id']}", headers=_auth(user_a.token))
        ).json()
        assert detail["caption"]
        assert detail["image_url"] is None


async def test_other_user_cannot_see_overlay_generation_or_content(
    api: httpx.AsyncClient,
    user_a: TestUser,
    user_b: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)
    await _upload_logo(api, user_a, kit_id)
    await _save_key(api, user_a)
    res = await api.post(
        "/api/v1/generations",
        headers=_auth(user_a.token),
        json=_body(kit_id, logo_overlay={"logo": "primary", "position": "top_right"}),
    )
    final = await wait_terminal(api, user_a.token, res.json()["id"])

    gen_res = await api.get(f"/api/v1/generations/{final['id']}", headers=_auth(user_b.token))
    assert gen_res.status_code == 404
    content_res = await api.get(
        f"/api/v1/content/{final['content_id']}", headers=_auth(user_b.token)
    )
    assert content_res.status_code == 404
