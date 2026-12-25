"""Integration tests for GET /api/v1/content/{content_id} (T019)."""

from __future__ import annotations

import asyncio
import io
from uuid import uuid4

import httpx
import pytest
from PIL import Image
from pydantic import SecretStr

from app.config import Settings
from app.db.user_db import user_db_for
from app.storage import signing
from tests.integration.conftest import TestUser
from tests.support.generations import wait_terminal

pytestmark = pytest.mark.anyio


def _png_1x1() -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (1, 1), (17, 34, 51, 255)).save(buf, format="PNG")
    return buf.getvalue()


_PNG_1X1 = _png_1x1()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_content_detail_signed_url_200_then_expired_and_isolation(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
    user_b: TestUser,
) -> None:
    kit_res = await api.post(
        "/api/v1/brand-kits",
        headers=_auth(user_a.token),
        json={
            "name": f"Detail Kit {uuid4().hex[:6]}",
            "colors": [{"hex": "#112233", "role": "primary"}],
            "fonts": {
                "heading": {"family": "Inter", "fallback": "sans-serif"},
                "body": {"family": "Inter", "fallback": "sans-serif"},
            },
        },
    )
    assert kit_res.status_code == 201
    kit_id = kit_res.json()["id"]

    logo_res = await api.put(
        f"/api/v1/brand-kits/{kit_id}/logos/primary",
        headers=_auth(user_a.token),
        files={"file": ("logo.png", _PNG_1X1, "image/png")},
    )
    assert logo_res.status_code == 200

    key_res = await api.put(
        "/api/v1/credentials/gemini",
        headers=_auth(user_a.token),
        json={"api_key": f"fake-ok-{uuid4().hex}"},
    )
    assert key_res.status_code == 200

    gen_res = await api.post(
        "/api/v1/generations",
        headers=_auth(user_a.token),
        json={
            "brand_kit_id": kit_id,
            "platform": "facebook",
            "provider": "gemini",
            "text_model": "fake-text-gemini",
            "image_model": "fake-image-gemini",
            "brief": "Fresh summer roast available in all stores now.",
            "goal": "announcement",
            "call_to_action": None,
            "include_hashtags": True,
            "output": "caption_and_image",
            "logo_overlay": None,
        },
    )
    assert gen_res.status_code == 202
    final = await wait_terminal(api, user_a.token, gen_res.json()["id"])
    assert final["status"] == "succeeded"
    content_id = final["content_id"]
    assert content_id is not None

    detail_res = await api.get(f"/api/v1/content/{content_id}", headers=_auth(user_a.token))
    assert detail_res.status_code == 200
    detail = detail_res.json()
    assert detail["caption"]
    assert isinstance(detail["hashtags"], list)
    assert detail["versions"] == [
        {
            "id": content_id,
            "created_at": detail["created_at"],
            "source_content_id": None,
        }
    ]
    assert detail["regeneration"]["brand_kit_id"] == kit_id
    assert detail["regeneration"]["image_retry_available"] is False
    assert detail["brand_kit_snapshot"]["logo_kinds"] == ["primary"]
    assert "logos" not in detail["brand_kit_snapshot"]
    assert "storage_path" not in detail_res.text

    assert detail["image_url"]
    assert detail["download_url"]
    assert "download=marketly-facebook-" in detail["download_url"]
    assert ".png" in detail["download_url"]

    async with httpx.AsyncClient(timeout=10.0) as dl:
        img_resp = await dl.get(detail["image_url"])
    assert img_resp.status_code == 200
    opened = Image.open(io.BytesIO(img_resp.content))
    assert opened.format == "PNG"

    # Re-sign with expires_in=1 and verify expiry returns 400 (same as test_signed_url_expires).
    db = user_db_for(user_a.id, SecretStr(user_a.token), integration_settings)
    try:
        row = (
            await db.table("content_items").select("image_path").eq("id", content_id).execute()
        ).data[0]
        image_path = str(row["image_path"])
    finally:
        await db.aclose()

    short_url, _ = await signing.signed_url(
        integration_settings,
        "generated-images",
        image_path,
        expires_in=1,
    )
    async with httpx.AsyncClient(timeout=10.0) as dl:
        immediate = await dl.get(short_url)
        assert immediate.status_code == 200
        await asyncio.sleep(2.1)
        expired = await dl.get(short_url)
        assert expired.status_code == 400

    other = await api.get(f"/api/v1/content/{content_id}", headers=_auth(user_b.token))
    assert other.status_code == 404
    assert other.json()["error"]["code"] == "content.not_found"
