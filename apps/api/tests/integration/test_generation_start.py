"""Integration tests for POST /api/v1/generations precondition checks (T017)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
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
from tests.support.generations import RecorderState, install_recording_adapter
from tests.support.tokens import KeyPair, jwks_document, jwks_transport, make_token

pytestmark = pytest.mark.anyio


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _create_kit(api: httpx.AsyncClient, user: TestUser, name: str = "Gen Kit") -> str:
    res = await api.post(
        "/api/v1/brand-kits",
        headers=_auth(user.token),
        json={
            "name": f"{name} {uuid4().hex[:6]}",
            "colors": [{"hex": "#112233", "role": "primary"}],
            "fonts": {
                "heading": {"family": "Inter", "fallback": "sans-serif"},
                "body": {"family": "Inter", "fallback": "sans-serif"},
            },
        },
    )
    assert res.status_code == 201
    return str(res.json()["id"])


async def _save_key(
    api: httpx.AsyncClient,
    user: TestUser,
    provider: str = "gemini",
    key_prefix: str = "fake-ok",
) -> None:
    res = await api.put(
        f"/api/v1/credentials/{provider}",
        headers=_auth(user.token),
        json={"api_key": f"{key_prefix}-{uuid4().hex}"},
    )
    assert res.status_code == 200


def _valid_body(kit_id: str, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "brand_kit_id": kit_id,
        "platform": "instagram",
        "provider": "gemini",
        "text_model": "fake-text-gemini",
        "image_model": "fake-image-gemini",
        "brief": "Launch our new espresso blend this Friday morning.",
        "goal": "promotion",
        "call_to_action": "Order online today",
        "include_hashtags": True,
        "output": "caption_and_image",
        "logo_overlay": None,
    }
    body.update(overrides)
    return body


async def test_missing_brand_kit_422(api: httpx.AsyncClient, user_a: TestUser) -> None:
    body = _valid_body(str(uuid4()))
    del body["brand_kit_id"]
    res = await api.post("/api/v1/generations", headers=_auth(user_a.token), json=body)
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "validation.failed"
    assert "brand_kit_id" in res.json()["error"]["details"]["fields"]


async def test_other_users_kit_404(
    api: httpx.AsyncClient,
    user_a: TestUser,
    user_b: TestUser,
) -> None:
    kit_a = await _create_kit(api, user_a)
    await _save_key(api, user_b, "gemini", "fake-ok")

    res = await api.post(
        "/api/v1/generations",
        headers=_auth(user_b.token),
        json=_valid_body(kit_a),
    )
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "brand_kit.not_found"


async def test_no_key_409_missing(api: httpx.AsyncClient, user_a: TestUser) -> None:
    kit_a = await _create_kit(api, user_a)
    res = await api.post(
        "/api/v1/generations",
        headers=_auth(user_a.token),
        json=_valid_body(kit_a),
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "credentials.missing"


async def test_invalid_key_409_invalid(
    integration_settings: Settings,
    user_a: TestUser,
) -> None:
    app = create_app(integration_settings)
    recorder = install_recording_adapter(app, state=RecorderState())
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        kit_a = await _create_kit(client, user_a)
        await _save_key(client, user_a, "gemini", "fake-invalid")
        recorder.calls.clear()

        res = await client.post(
            "/api/v1/generations",
            headers=_auth(user_a.token),
            json=_valid_body(kit_a),
        )
        assert res.status_code == 409
        assert res.json()["error"]["code"] == "credentials.invalid"
        assert recorder.calls == []


async def test_no_defaults(api: httpx.AsyncClient, user_a: TestUser) -> None:
    kit_a = await _create_kit(api, user_a)
    for field in ("provider", "text_model"):
        body = _valid_body(kit_a)
        del body[field]
        res = await api.post("/api/v1/generations", headers=_auth(user_a.token), json=body)
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "validation.failed"

    missing_img = _valid_body(kit_a, output="caption_and_image", image_model=None)
    res_img = await api.post("/api/v1/generations", headers=_auth(user_a.token), json=missing_img)
    assert res_img.status_code == 422
    assert res_img.json()["error"]["code"] == "validation.failed"
    assert "image_model" in res_img.json()["error"]["details"]["fields"]


async def test_token_under_360s_401(
    integration_settings: Settings,
    user_a: TestUser,
) -> None:
    key_pair = KeyPair.generate("ES256")
    jwks_client = httpx.AsyncClient(transport=jwks_transport(jwks_document(key_pair)))
    app = create_app(integration_settings, http_client=jwks_client)
    short_token = make_token(
        key_pair,
        sub=str(user_a.id),
        email=user_a.email,
        iss=f"{str(integration_settings.supabase_url).rstrip('/')}/auth/v1",
        exp=int((datetime.now(UTC) + timedelta(seconds=300)).timestamp()),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        res = await client.post(
            "/api/v1/generations",
            headers=_auth(short_token),
            json=_valid_body(str(uuid4())),
        )
        assert res.status_code == 401
        assert res.json()["error"]["code"] == "auth.token_expired"


def _png_bytes(width: int = 200, height: int = 200) -> bytes:
    from io import BytesIO

    from PIL import Image

    buf = BytesIO()
    Image.new("RGBA", (width, height), (255, 0, 0, 255)).save(buf, format="PNG")
    return buf.getvalue()


async def _upload_logo(api: httpx.AsyncClient, user: TestUser, kit_id: str, kind: str) -> None:
    res = await api.put(
        f"/api/v1/brand-kits/{kit_id}/logos/{kind}",
        headers=_auth(user.token),
        files={"file": (f"{kind}.png", _png_bytes(), "image/png")},
    )
    assert res.status_code in (200, 201), res.text


async def test_logo_overlay_on_caption_only_is_refused_422(
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_a = await _create_kit(api, user_a)
    body = _valid_body(
        kit_a,
        output="caption",
        image_model=None,
        logo_overlay={"logo": "primary", "position": "bottom_right"},
    )
    res = await api.post("/api/v1/generations", headers=_auth(user_a.token), json=body)
    assert res.status_code == 422
    err = res.json()["error"]
    assert err["code"] == "validation.failed"
    assert err["details"]["fields"]["logo_overlay"] == "requires_image"


async def test_logo_overlay_with_a_logo_the_kit_lacks_is_refused_422(
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_a = await _create_kit(api, user_a)
    await _upload_logo(api, user_a, kit_a, "primary")
    body = _valid_body(kit_a, logo_overlay={"logo": "light", "position": "top_left"})
    res = await api.post("/api/v1/generations", headers=_auth(user_a.token), json=body)
    assert res.status_code == 422
    err = res.json()["error"]
    assert err["code"] == "brand_kit.logo_missing"
    assert err["details"] == {"logo": "light"}
    assert err["message"] == (
        "This Brand Kit doesn't have the selected logo. Upload it or choose another logo."
    )


async def test_logo_overlay_on_a_missing_kit_is_404_not_logo_missing(
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    body = _valid_body(str(uuid4()), logo_overlay={"logo": "primary", "position": "top_left"})
    res = await api.post("/api/v1/generations", headers=_auth(user_a.token), json=body)
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "brand_kit.not_found"


async def test_logo_overlay_is_stored_with_the_generation_202(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_a = await _create_kit(api, user_a)
    await _upload_logo(api, user_a, kit_a, "primary")
    await _save_key(api, user_a, "gemini", "fake-ok")
    overlay = {"logo": "primary", "position": "bottom_right"}
    res = await api.post(
        "/api/v1/generations",
        headers=_auth(user_a.token),
        json=_valid_body(kit_a, logo_overlay=overlay),
    )
    assert res.status_code == 202, res.text

    db = user_db_for(user_a.id, SecretStr(user_a.token), integration_settings)
    try:
        rows = (
            await db.table("generations")
            .select("logo_overlay")
            .eq("id", res.json()["id"])
            .execute()
        ).data
    finally:
        await db.aclose()
    assert rows[0]["logo_overlay"] == overlay


async def test_selection_stored_verbatim_and_prompt_version_recorded_202(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_a = await _create_kit(api, user_a)
    await _save_key(api, user_a, "openai", "fake-ok")

    body = _valid_body(
        kit_a,
        platform="linkedin",
        provider="openai",
        text_model="fake-text-openai",
        image_model="fake-image-openai",
    )
    res = await api.post("/api/v1/generations", headers=_auth(user_a.token), json=body)
    assert res.status_code == 202
    created = res.json()
    gen_id = created["id"]
    assert res.headers["Location"] == f"/api/v1/generations/{gen_id}"
    assert created["status"] == "queued"
    assert created["stage"] is None
    assert created["content_id"] is None
    assert created["provider"] == "openai"
    assert created["text_model"] == "fake-text-openai"
    assert created["image_model"] == "fake-image-openai"

    from pydantic import SecretStr

    from app.db.user_db import user_db_for

    db = user_db_for(user_a.id, SecretStr(user_a.token), integration_settings)
    try:
        row_resp = await db.table("generations").select("*").eq("id", gen_id).execute()
        assert len(row_resp.data) == 1
        assert row_resp.data[0]["prompt_version"] == "v1"
    finally:
        await db.aclose()
