"""Integration tests for background generation runner (US1 part, T018)."""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from httpx import ASGITransport
from pydantic import SecretStr

from app.config import Settings
from app.db.user_db import user_db_for
from app.main import create_app
from app.repositories.generations import GenerationRepo
from app.schemas.credentials import Provider
from tests.integration.conftest import TestUser
from tests.support.generations import (
    RecorderState,
    install_recording_adapter,
    wait_terminal,
)

pytestmark = pytest.mark.anyio


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _create_kit(
    api: httpx.AsyncClient,
    user: TestUser,
    name: str = "Runner Kit",
    color_hex: str = "#112233",
) -> str:
    res = await api.post(
        "/api/v1/brand-kits",
        headers=_auth(user.token),
        json={
            "name": f"{name} {uuid4().hex[:6]}",
            "colors": [{"hex": color_hex, "role": "primary"}],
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


def _gen_body(kit_id: str, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "brand_kit_id": kit_id,
        "platform": "instagram",
        "provider": "gemini",
        "text_model": "fake-text-gemini",
        "image_model": "fake-image-gemini",
        "brief": "Summer espresso collection launch for coffee lovers.",
        "goal": "awareness",
        "call_to_action": "Visit our shop",
        "include_hashtags": True,
        "output": "caption_and_image",
        "logo_overlay": None,
    }
    body.update(overrides)
    return body


async def test_happy_path_stages(
    integration_settings: Settings,
    user_a: TestUser,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed_states: list[tuple[str, str | None]] = []
    finish_observed = asyncio.Event()
    orig_mark_running = GenerationRepo.mark_running
    orig_finish = GenerationRepo.finish

    async def spy_mark_running(self: GenerationRepo, gen_id: UUID, stage: Any) -> bool:
        ok = await orig_mark_running(self, gen_id, stage)
        if ok:
            observed_states.append(("running", stage))
        return ok

    async def spy_finish(
        self: GenerationRepo,
        gen_id: UUID,
        status: Any,
        error: Any,
        content: Any,
    ) -> bool:
        ok = await orig_finish(self, gen_id, status, error, content)
        if ok:
            observed_states.append((status, None))
            finish_observed.set()
        return ok

    monkeypatch.setattr(GenerationRepo, "mark_running", spy_mark_running)
    monkeypatch.setattr(GenerationRepo, "finish", spy_finish)

    app = create_app(integration_settings)
    recorder = install_recording_adapter(app)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        kit_id = await _create_kit(client, user_a)
        await _save_key(client, user_a, "gemini", "fake-ok")
        recorder.calls.clear()

        post_res = await client.post(
            "/api/v1/generations",
            headers=_auth(user_a.token),
            json=_gen_body(kit_id),
        )
        assert post_res.status_code == 202
        initial = post_res.json()
        observed_states.insert(0, (initial["status"], initial["stage"]))

        final = await wait_terminal(client, user_a.token, initial["id"])
        assert final["status"] == "succeeded"
        assert final["stage"] is None
        assert final["content_id"] is not None
        await asyncio.wait_for(finish_observed.wait(), timeout=5.0)
        assert observed_states == [
            ("queued", None),
            ("running", "caption"),
            ("running", "image"),
            ("running", "saving"),
            ("succeeded", None),
        ]
        assert [c.method for c in recorder.calls] == ["generate_caption", "generate_image"]


async def test_success_creates_content_item(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)
    await _save_key(api, user_a, "gemini", "fake-ok")

    post_res = await api.post(
        "/api/v1/generations",
        headers=_auth(user_a.token),
        json=_gen_body(kit_id),
    )
    assert post_res.status_code == 202
    final = await wait_terminal(api, user_a.token, post_res.json()["id"])
    assert final["status"] == "succeeded"
    content_id = final["content_id"]
    assert content_id is not None

    detail_res = await api.get(f"/api/v1/content/{content_id}", headers=_auth(user_a.token))
    assert detail_res.status_code == 200
    detail = detail_res.json()
    assert detail["caption"] == detail["original_caption"]
    assert len(detail["hashtags"]) >= 1
    # Instagram: the fake 1024 × 1024 image is fitted to 1080 × 1350 (feature 011).
    assert detail["image_width"] == 1080
    assert detail["image_height"] == 1350

    db = user_db_for(user_a.id, SecretStr(user_a.token), integration_settings)
    try:
        rows = (await db.table("content_items").select("*").eq("id", content_id).execute()).data
        assert len(rows) == 1
        assert rows[0]["image_path"] == f"{user_a.id}/{final['id']}/{content_id}.png"
    finally:
        await db.aclose()


async def test_caption_only_skips_image(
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
        await _save_key(client, user_a, "gemini", "fake-ok")
        recorder.calls.clear()

        res = await client.post(
            "/api/v1/generations",
            headers=_auth(user_a.token),
            json=_gen_body(kit_id, output="caption", image_model=None),
        )
        assert res.status_code == 202
        final = await wait_terminal(client, user_a.token, res.json()["id"])
        assert final["status"] == "succeeded"
        assert [c.method for c in recorder.calls] == ["generate_caption"]

        detail = (
            await client.get(
                f"/api/v1/content/{final['content_id']}",
                headers=_auth(user_a.token),
            )
        ).json()
        assert detail["image_url"] is None
        assert detail["download_url"] is None


async def test_only_requested_models_called(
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
        await _save_key(client, user_a, "openai", "fake-ok")
        recorder.calls.clear()

        res = await client.post(
            "/api/v1/generations",
            headers=_auth(user_a.token),
            json=_gen_body(
                kit_id,
                platform="linkedin",
                provider="openai",
                text_model="fake-text-openai",
                image_model="fake-image-openai",
            ),
        )
        assert res.status_code == 202
        final = await wait_terminal(client, user_a.token, res.json()["id"])
        assert final["status"] == "succeeded"
        assert [(c.provider, c.method, c.model_id, c.aspect_ratio) for c in recorder.calls] == [
            (Provider.OPENAI, "generate_caption", "fake-text-openai", None),
            (Provider.OPENAI, "generate_image", "fake-image-openai", "1.91:1"),
        ]


async def test_kit_edited_after_submit_uses_snapshot(
    integration_settings: Settings,
    user_a: TestUser,
) -> None:
    caption_entered = asyncio.Event()
    release_caption = asyncio.Event()
    captured_prompts: list[str] = []

    async def _hold_caption(_req: Any) -> None:
        caption_entered.set()
        await release_caption.wait()

    def _capture_image(req: Any) -> None:
        captured_prompts.append(req.prompt)

    state = RecorderState(on_caption=_hold_caption, on_image=_capture_image)
    app = create_app(integration_settings)
    install_recording_adapter(app, state=state)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        kit_id = await _create_kit(client, user_a, name="Original Kit", color_hex="#ABCDEF")
        await _save_key(client, user_a, "gemini", "fake-ok")

        post_res = await client.post(
            "/api/v1/generations",
            headers=_auth(user_a.token),
            json=_gen_body(kit_id),
        )
        assert post_res.status_code == 202
        gen_id = post_res.json()["id"]

        await asyncio.wait_for(caption_entered.wait(), timeout=5.0)
        patch_res = await client.patch(
            f"/api/v1/brand-kits/{kit_id}",
            headers=_auth(user_a.token),
            json={
                "name": "Mutated Kit",
                "colors": [{"hex": "#999999", "role": "primary"}],
            },
        )
        assert patch_res.status_code == 200
        release_caption.set()

        final = await wait_terminal(client, user_a.token, gen_id)
        assert final["status"] == "succeeded"
        assert captured_prompts and "#ABCDEF (primary)" in captured_prompts[0]
        assert "#999999" not in captured_prompts[0]

        detail = (
            await client.get(
                f"/api/v1/content/{final['content_id']}",
                headers=_auth(user_a.token),
            )
        ).json()
        assert detail["brand_kit_snapshot"]["name"].startswith("Original Kit")


async def test_kit_deleted_after_submit_still_succeeds(
    integration_settings: Settings,
    user_a: TestUser,
) -> None:
    caption_entered = asyncio.Event()
    release_caption = asyncio.Event()

    async def _hold_caption(_req: Any) -> None:
        caption_entered.set()
        await release_caption.wait()

    app = create_app(integration_settings)
    install_recording_adapter(app, state=RecorderState(on_caption=_hold_caption))

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        kit_id = await _create_kit(client, user_a, name="Ephemeral Kit")
        await _save_key(client, user_a, "gemini", "fake-ok")

        post_res = await client.post(
            "/api/v1/generations",
            headers=_auth(user_a.token),
            json=_gen_body(kit_id),
        )
        assert post_res.status_code == 202
        gen_id = post_res.json()["id"]

        await asyncio.wait_for(caption_entered.wait(), timeout=5.0)
        del_res = await client.delete(f"/api/v1/brand-kits/{kit_id}", headers=_auth(user_a.token))
        assert del_res.status_code == 204
        release_caption.set()

        final = await wait_terminal(client, user_a.token, gen_id)
        assert final["status"] == "succeeded"
        detail = (
            await client.get(
                f"/api/v1/content/{final['content_id']}",
                headers=_auth(user_a.token),
            )
        ).json()
        assert detail["brand_kit_snapshot"]["name"].startswith("Ephemeral Kit")


async def test_other_user_generation_404(
    api: httpx.AsyncClient,
    user_a: TestUser,
    user_b: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)
    await _save_key(api, user_a, "gemini", "fake-ok")

    post_res = await api.post(
        "/api/v1/generations",
        headers=_auth(user_a.token),
        json=_gen_body(kit_id, output="caption", image_model=None),
    )
    assert post_res.status_code == 202
    gen_id = post_res.json()["id"]
    await wait_terminal(api, user_a.token, gen_id)

    get_b = await api.get(f"/api/v1/generations/{gen_id}", headers=_auth(user_b.token))
    assert get_b.status_code == 404
    assert get_b.json()["error"]["code"] == "generation.not_found"


async def test_started_at_set_once(
    integration_settings: Settings,
    user_a: TestUser,
) -> None:
    started_during_caption: list[str] = []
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
        await _save_key(client, user_a, "gemini", "fake-ok")

        post_res = await client.post(
            "/api/v1/generations",
            headers=_auth(user_a.token),
            json=_gen_body(kit_id),
        )
        gen_id = post_res.json()["id"]
        assert post_res.json()["started_at"] is None

        await asyncio.wait_for(image_entered.wait(), timeout=5.0)
        mid = (
            await client.get(f"/api/v1/generations/{gen_id}", headers=_auth(user_a.token))
        ).json()
        assert mid["started_at"] is not None
        started_during_caption.append(mid["started_at"])
        await asyncio.sleep(0.05)
        release_image.set()

        final = await wait_terminal(client, user_a.token, gen_id)
        assert final["status"] == "succeeded"
        assert final["started_at"] == started_during_caption[0]


async def test_job_finishes_without_polling(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)
    await _save_key(api, user_a, "gemini", "fake-ok")

    post_res = await api.post(
        "/api/v1/generations",
        headers=_auth(user_a.token),
        json=_gen_body(kit_id),
    )
    assert post_res.status_code == 202
    gen_id = post_res.json()["id"]

    # Do not call GET /generations/{id} while it runs; check Postgres directly after yielding.
    db = user_db_for(user_a.id, SecretStr(user_a.token), integration_settings)
    try:
        for _ in range(100):
            row = (await db.table("generations").select("status").eq("id", gen_id).execute()).data[
                0
            ]
            if row["status"] == "succeeded":
                break
            await asyncio.sleep(0.05)
        else:
            pytest.fail("Background job did not finish without polling")
        items = (
            await db.table("content_items").select("id").eq("generation_id", gen_id).execute()
        ).data
        assert len(items) == 1
    finally:
        await db.aclose()


async def test_instagram_long_caption_fitted(
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    from app.generation.captions import utf16_len

    kit_id = await _create_kit(api, user_a)
    await _save_key(api, user_a, "gemini", "fake-long-caption")

    post_res = await api.post(
        "/api/v1/generations",
        headers=_auth(user_a.token),
        json=_gen_body(kit_id, platform="instagram", output="caption", image_model=None),
    )
    assert post_res.status_code == 202
    final = await wait_terminal(api, user_a.token, post_res.json()["id"])
    assert final["status"] == "succeeded"

    detail = (
        await api.get(f"/api/v1/content/{final['content_id']}", headers=_auth(user_a.token))
    ).json()
    combined = f"{detail['caption']}\n\n{' '.join(detail['hashtags'])}"
    assert utf16_len(combined) <= 2200
    assert len(detail["hashtags"]) == 5
    assert detail["caption"].endswith("…")


@pytest.mark.parametrize("platform", ["linkedin", "facebook"])
async def test_linkedin_and_facebook_hashtags_at_most_3(
    api: httpx.AsyncClient,
    user_a: TestUser,
    platform: str,
) -> None:
    kit_id = await _create_kit(api, user_a)
    await _save_key(api, user_a, "gemini", "fake-long-caption")

    post_res = await api.post(
        "/api/v1/generations",
        headers=_auth(user_a.token),
        json=_gen_body(kit_id, platform=platform, output="caption", image_model=None),
    )
    assert post_res.status_code == 202
    final = await wait_terminal(api, user_a.token, post_res.json()["id"])
    assert final["status"] == "succeeded"

    detail = (
        await api.get(f"/api/v1/content/{final['content_id']}", headers=_auth(user_a.token))
    ).json()
    assert len(detail["hashtags"]) <= 3


async def test_hashtags_off_stores_empty_list(
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)
    await _save_key(api, user_a, "gemini", "fake-ok")

    post_res = await api.post(
        "/api/v1/generations",
        headers=_auth(user_a.token),
        json=_gen_body(kit_id, include_hashtags=False, output="caption", image_model=None),
    )
    assert post_res.status_code == 202
    final = await wait_terminal(api, user_a.token, post_res.json()["id"])
    assert final["status"] == "succeeded"

    detail = (
        await api.get(f"/api/v1/content/{final['content_id']}", headers=_auth(user_a.token))
    ).json()
    assert detail["hashtags"] == []


async def test_arabic_brief_caption_is_arabic(
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)
    await _save_key(api, user_a, "gemini", "fake-ok")

    post_res = await api.post(
        "/api/v1/generations",
        headers=_auth(user_a.token),
        json=_gen_body(
            kit_id,
            brief="أطلقنا قهوة الصباح المحمصة حديثاً لجميع عشاق القهوة.",
            output="caption",
            image_model=None,
        ),
    )
    assert post_res.status_code == 202
    final = await wait_terminal(api, user_a.token, post_res.json()["id"])
    assert final["status"] == "succeeded"

    detail = (
        await api.get(f"/api/v1/content/{final['content_id']}", headers=_auth(user_a.token))
    ).json()
    arabic_chars = sum(1 for ch in detail["caption"] if "\u0600" <= ch <= "\u06ff")
    assert arabic_chars >= 10


async def test_image_failure_keeps_caption(
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    from app.providers.errors import PROVIDER_MESSAGES

    kit_id = await _create_kit(api, user_a)
    await _save_key(api, user_a, "gemini", "fake-image-fails")

    post_res = await api.post(
        "/api/v1/generations",
        headers=_auth(user_a.token),
        json=_gen_body(kit_id),
    )
    assert post_res.status_code == 202
    final = await wait_terminal(api, user_a.token, post_res.json()["id"])
    assert final["status"] == "partially_succeeded"
    assert final["stage"] is None
    assert final["content_id"] is not None
    assert final["error"]["code"] == "provider.unavailable"
    assert final["error"]["message"] == PROVIDER_MESSAGES["provider.unavailable"]

    detail = (
        await api.get(f"/api/v1/content/{final['content_id']}", headers=_auth(user_a.token))
    ).json()
    assert detail["caption"]
    assert detail["image_url"] is None
    assert detail["image_width"] is None
    assert detail["image_height"] is None


@pytest.mark.parametrize(
    "error_code",
    [
        "provider.invalid_credentials",
        "provider.quota_exceeded",
        "provider.rate_limited",
        "provider.content_blocked",
        "provider.model_unavailable",
        "provider.timeout",
        "provider.unavailable",
        "provider.bad_response",
    ],
)
async def test_every_provider_error_has_standard_message(
    integration_settings: Settings,
    user_a: TestUser,
    error_code: Any,
) -> None:
    from app.providers.errors import PROVIDER_MESSAGES, ProviderError

    def _raise_on_caption(_req: Any) -> None:
        raise ProviderError(error_code, retry_after=0.0, detail="raw upstream sk-secret-detail")

    app = create_app(integration_settings)
    install_recording_adapter(app, state=RecorderState(on_caption=_raise_on_caption))

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        kit_id = await _create_kit(client, user_a)
        await _save_key(client, user_a, "gemini", "fake-ok")

        post_res = await client.post(
            "/api/v1/generations",
            headers=_auth(user_a.token),
            json=_gen_body(kit_id, output="caption", image_model=None),
        )
        assert post_res.status_code == 202
        final = await wait_terminal(client, user_a.token, post_res.json()["id"])
        assert final["status"] == "failed"
        assert final["content_id"] is None
        assert final["error"]["code"] == error_code
        assert final["error"]["message"] == PROVIDER_MESSAGES[error_code]
        assert "raw upstream" not in final["error"]["message"]


async def test_bad_json_retried_once_then_failed(
    integration_settings: Settings,
    user_a: TestUser,
) -> None:
    from app.providers.errors import PROVIDER_MESSAGES

    app = create_app(integration_settings)
    recorder = install_recording_adapter(app)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        kit_id = await _create_kit(client, user_a)
        await _save_key(client, user_a, "gemini", "fake-bad-json")
        recorder.calls.clear()

        post_res = await client.post(
            "/api/v1/generations",
            headers=_auth(user_a.token),
            json=_gen_body(kit_id, output="caption", image_model=None),
        )
        assert post_res.status_code == 202
        final = await wait_terminal(client, user_a.token, post_res.json()["id"])
        assert final["status"] == "failed"
        assert final["content_id"] is None
        assert final["error"]["code"] == "provider.bad_response"
        assert final["error"]["message"] == PROVIDER_MESSAGES["provider.bad_response"]
        assert [c.method for c in recorder.calls] == ["generate_caption", "generate_caption"]


async def test_invalid_key_during_job_marks_credential_invalid(
    integration_settings: Settings,
    user_a: TestUser,
) -> None:
    from app.providers.errors import ProviderError

    def _raise_invalid(_req: Any) -> None:
        raise ProviderError("provider.invalid_credentials", detail="revoked mid-flight")

    app = create_app(integration_settings)
    install_recording_adapter(app, state=RecorderState(on_caption=_raise_invalid))

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        kit_id = await _create_kit(client, user_a)
        await _save_key(client, user_a, "gemini", "fake-ok")

        post_res = await client.post(
            "/api/v1/generations",
            headers=_auth(user_a.token),
            json=_gen_body(kit_id, output="caption", image_model=None),
        )
        assert post_res.status_code == 202
        final = await wait_terminal(client, user_a.token, post_res.json()["id"])
        assert final["status"] == "failed"
        assert final["error"]["code"] == "provider.invalid_credentials"

        creds = (await client.get("/api/v1/credentials", headers=_auth(user_a.token))).json()
        gemini_cred = next(item for item in creds["items"] if item["provider"] == "gemini")
        assert gemini_cred["status"] == "invalid"
        assert gemini_cred["last_error_code"] == "provider.invalid_credentials"

        retry_res = await client.post(
            "/api/v1/generations",
            headers=_auth(user_a.token),
            json=_gen_body(kit_id, output="caption", image_model=None),
        )
        assert retry_res.status_code == 409
        assert retry_res.json()["error"]["code"] == "credentials.invalid"


async def test_caption_failure_is_failed_without_content(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)
    await _save_key(api, user_a, "gemini", "fake-quota")

    post_res = await api.post(
        "/api/v1/generations",
        headers=_auth(user_a.token),
        json=_gen_body(kit_id),
    )
    assert post_res.status_code == 202
    final = await wait_terminal(api, user_a.token, post_res.json()["id"])
    assert final["status"] == "failed"
    assert final["content_id"] is None
    assert final["error"]["code"] == "provider.quota_exceeded"

    db = user_db_for(user_a.id, SecretStr(user_a.token), integration_settings)
    try:
        rows = (
            await db.table("content_items").select("id").eq("generation_id", final["id"]).execute()
        ).data
        assert rows == []
    finally:
        await db.aclose()


@pytest.mark.parametrize(
    ("platform", "requested", "saved"),
    [
        ("instagram", (1088, 1360), (1080, 1350)),
        ("facebook", (1088, 1088), (1080, 1080)),
        ("linkedin", (1200, 640), (1200, 627)),
    ],
)
async def test_exact_platform_size_end_to_end_gen_ac9(
    integration_settings: Settings,
    user_a: TestUser,
    platform: str,
    requested: tuple[int, int],
    saved: tuple[int, int],
) -> None:
    """Feature 011 US1: the OpenAI fake is asked for a 16-px-rounded size; the stored image
    is exactly the platform size, both in the row and in the PNG itself."""
    app = create_app(integration_settings)
    recorder = install_recording_adapter(app)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        kit_id = await _create_kit(client, user_a)
        await _save_key(client, user_a, "openai", "fake-ok")
        recorder.calls.clear()

        post_res = await client.post(
            "/api/v1/generations",
            headers=_auth(user_a.token),
            json=_gen_body(
                kit_id,
                platform=platform,
                provider="openai",
                text_model="fake-text-openai",
                image_model="fake-image-openai",
            ),
        )
        assert post_res.status_code == 202
        final = await wait_terminal(client, user_a.token, post_res.json()["id"])
        assert final["status"] == "succeeded"

        image_calls = [c for c in recorder.calls if c.method == "generate_image"]
        assert [c.size for c in image_calls] == [requested]

        detail = (
            await client.get(f"/api/v1/content/{final['content_id']}", headers=_auth(user_a.token))
        ).json()
        assert (detail["image_width"], detail["image_height"]) == saved

    db = user_db_for(user_a.id, SecretStr(user_a.token), integration_settings)
    try:
        rows = (
            await db.table("content_items")
            .select("image_path")
            .eq("id", final["content_id"])
            .execute()
        ).data
        png = await db.storage.from_("generated-images").download(rows[0]["image_path"])
    finally:
        await db.aclose()

    from io import BytesIO

    from PIL import Image

    with Image.open(BytesIO(png)) as stored:
        assert stored.format == "PNG"
        assert stored.size == saved
