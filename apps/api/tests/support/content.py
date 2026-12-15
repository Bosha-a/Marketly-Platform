"""Shared integration test helpers for seeding and inspecting ``content_items`` (013)."""

from __future__ import annotations

import io
from collections.abc import Callable, Mapping
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

import httpx
from PIL import Image
from pydantic import SecretStr

from app.config import Settings
from app.db.user_db import user_db_for

if TYPE_CHECKING:
    from datetime import datetime

    from tests.integration.conftest import TestUser


def _make_png_1x1() -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (1, 1), (17, 34, 51, 255)).save(buf, format="PNG")
    return buf.getvalue()


PNG_1X1 = _make_png_1x1()


@asynccontextmanager
async def _admin_client(
    settings: Settings,
    existing: httpx.AsyncClient | None = None,
) -> Any:
    if existing is not None:
        yield existing
        return
    base_url = str(settings.supabase_url).rstrip("/")
    service_key = settings.supabase_service_role_key.get_secret_value()
    async with httpx.AsyncClient(
        base_url=base_url,
        headers={
            "apikey": service_key,
            "Authorization": f"Bearer {service_key}",
        },
        timeout=10.0,
    ) as client:
        yield client


async def admin_patch_content_item(
    settings: Settings,
    content_id: UUID | str,
    fields: Mapping[str, Any],
    *,
    supabase_admin: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Privileged update of ``content_items`` for test setup (e.g. ``created_at``)."""
    async with _admin_client(settings, supabase_admin) as client:
        resp = await client.patch(
            f"/rest/v1/content_items?id=eq.{content_id}",
            headers={"Prefer": "return=representation"},
            json=dict(fields),
        )
        resp.raise_for_status()
        rows = resp.json()
        assert rows, f"No content_item updated for id={content_id}"
        return dict(rows[0])


async def admin_insert_content_item(
    settings: Settings,
    row: Mapping[str, Any],
    *,
    supabase_admin: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Privileged insert into ``content_items`` for tests needing controlled columns."""
    async with _admin_client(settings, supabase_admin) as client:
        resp = await client.post(
            "/rest/v1/content_items",
            headers={"Prefer": "return=representation"},
            json=dict(row),
        )
        resp.raise_for_status()
        rows = resp.json()
        assert rows
        return dict(rows[0])


async def seed_content_items(
    user: TestUser,
    count: int,
    *,
    settings: Settings | None = None,
    supabase_admin: httpx.AsyncClient | None = None,
    created_at: datetime | None = None,
    platform: str | None = None,
    caption: str | Callable[[int], str] | None = None,
    with_image: bool = True,
    favorite: bool = False,
    kit: Mapping[str, Any] | None = None,
    hashtags: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Seed ``count`` real content items through ``finish_generation`` under ``user``'s token."""
    if settings is None:
        from tests.integration.conftest import _load_integration_settings

        settings = _load_integration_settings()

    platforms = ("instagram", "facebook", "linkedin")
    default_kit: dict[str, Any] = {
        "id": str(uuid4()),
        "name": "Seeded Kit",
        "colors": [{"hex": "#112233", "role": "primary"}],
        "fonts": {
            "heading": {"family": "Inter", "fallback": "sans-serif"},
            "body": {"family": "Inter", "fallback": "sans-serif"},
        },
        "logo_kinds": [],
    }
    snapshot = dict(kit) if kit is not None else default_kit
    kit_id_raw = snapshot.get("id")
    # Only pass brand_kit_id if caller explicitly supplied an existing DB kit id;
    # otherwise leave null so snapshots for deleted/synthetic kits work cleanly.
    brand_kit_id = str(kit_id_raw) if kit is not None and kit.get("_persisted") else None
    snapshot.pop("_persisted", None)

    db = user_db_for(user.id, SecretStr(user.token), settings)
    seeded: list[dict[str, Any]] = []
    try:
        bucket = db.storage.from_("generated-images")
        for idx in range(count):
            gen_id = uuid4()
            content_id = uuid4()
            item_platform = platform or platforms[idx % len(platforms)]
            if callable(caption):
                item_caption = caption(idx)
            elif caption is not None:
                item_caption = caption
            else:
                item_caption = f"Seeded post caption #{idx + 1}"

            image_path: str | None = None
            image_width: int | None = None
            image_height: int | None = None
            image_model: str | None = None
            output_mode = "caption"
            if with_image:
                image_path = f"{user.id}/{gen_id}/{content_id}.png"
                image_width = 1080
                image_height = 1080
                image_model = "fake-image-gemini"
                output_mode = "caption_and_image"
                await bucket.upload(
                    image_path,
                    PNG_1X1,
                    {"content-type": "image/png", "x-upsert": "false"},
                )

            await (
                db.table("generations")
                .insert(
                    {
                        "id": str(gen_id),
                        "user_id": str(user.id),
                        "brand_kit_id": brand_kit_id,
                        "brand_kit_snapshot": snapshot,
                        "platform": item_platform,
                        "provider": "gemini",
                        "text_model": "fake-text-gemini",
                        "image_model": image_model,
                        "brief": "Seeded generation brief for content library testing.",
                        "goal": "awareness",
                        "call_to_action": None,
                        "include_hashtags": bool(hashtags),
                        "output": output_mode,
                        "prompt_version": "v1",
                        "status": "queued",
                    }
                )
                .execute()
            )
            fin = await db.rpc(
                "finish_generation",
                {
                    "p_generation_id": str(gen_id),
                    "p_status": "succeeded",
                    "p_error": None,
                    "p_content": {
                        "id": str(content_id),
                        "caption": item_caption,
                        "original_caption": item_caption,
                        "hashtags": hashtags if hashtags is not None else ["marketly"],
                        "image_path": image_path,
                        "image_width": image_width,
                        "image_height": image_height,
                        "is_favorite": favorite,
                    },
                },
            ).execute()
            assert fin.data is True

            if created_at is not None:
                row = await admin_patch_content_item(
                    settings,
                    content_id,
                    {"created_at": created_at.isoformat()},
                    supabase_admin=supabase_admin,
                )
            else:
                got = (
                    await db.table("content_items").select("*").eq("id", str(content_id)).execute()
                )
                row = dict(got.data[0])
            seeded.append(row)
    finally:
        await db.aclose()
    return seeded
