"""Regression probe proving PostgREST ``imatch`` with ``re.escape`` (T002, research R2)."""

from __future__ import annotations

import re
from uuid import uuid4

import pytest
from pydantic import SecretStr

from app.config import Settings
from app.db.user_db import user_db_for
from tests.integration.conftest import TestUser
from tests.support.content import admin_db

pytestmark = pytest.mark.anyio


async def test_postgrest_imatch_literal_search_probe(
    integration_settings: Settings,
    user_a: TestUser,
) -> None:
    """Verify PostgREST ``caption=imatch.<re.escape(term)>`` matches literally."""
    captions = [
        "50% off",
        "500 off",
        "a_b",
        "axb",
        "star * day",
        "back\\slash",
        "عرض BrandName الجديد اليوم",
    ]

    db = user_db_for(user_a.id, SecretStr(user_a.token), integration_settings)
    admin = admin_db(integration_settings)
    try:
        snapshot = {
            "id": str(uuid4()),
            "name": "Probe Kit",
            "colors": [{"hex": "#112233", "role": "primary"}],
            "fonts": {
                "heading": {"family": "Inter", "fallback": "sans-serif"},
                "body": {"family": "Inter", "fallback": "sans-serif"},
            },
            "logo_kinds": [],
        }

        for caption in captions:
            gen_id = str(uuid4())
            await (
                admin.table("generations")
                .insert(
                    {
                        "id": gen_id,
                        "user_id": str(user_a.id),
                        "brand_kit_id": None,
                        "brand_kit_snapshot": snapshot,
                        "platform": "instagram",
                        "provider": "gemini",
                        "text_model": "fake-text-gemini",
                        "image_model": None,
                        "brief": "Probe brief for PostgREST imatch verification.",
                        "goal": "awareness",
                        "call_to_action": None,
                        "include_hashtags": False,
                        "output": "caption",
                        "prompt_version": "v1",
                        "status": "queued",
                    }
                )
                .execute()
            )
            finished = await db.rpc(
                "finish_generation",
                {
                    "p_generation_id": gen_id,
                    "p_status": "succeeded",
                    "p_error": None,
                    "p_content": {
                        "id": str(uuid4()),
                        "caption": caption,
                        "original_caption": caption,
                        "hashtags": [],
                        "image_path": None,
                        "image_width": None,
                        "image_height": None,
                        "is_favorite": False,
                    },
                },
            ).execute()
            assert finished.data is True

        probes = [
            ("50%", ["50% off"]),
            ("a_b", ["a_b"]),
            ("*", ["star * day"]),
            ("\\", ["back\\slash"]),
            ("عرض brandname", ["عرض BrandName الجديد اليوم"]),
            ("50% off", ["50% off"]),
        ]

        for term, expected in probes:
            escaped = re.escape(term)
            resp = await (
                db.table("content_items")
                .select("caption")
                .filter("caption", "imatch", escaped)
                .execute()
            )
            matched = [row["caption"] for row in resp.data]
            assert matched == expected, f"term={term!r} escaped={escaped!r} matched={matched!r}"
    finally:
        await admin.aclose()
        await db.aclose()
