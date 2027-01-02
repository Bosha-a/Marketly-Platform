"""Integration tests for Brand Kit CRUD, limit, isolation, and snapshots (T009, T014, T015)."""

from __future__ import annotations

import asyncio
import time
from typing import Any, cast
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from app.config import Settings
from app.db.user_db import user_db_for
from tests.integration.conftest import TestUser
from tests.support.content import admin_db

pytestmark = pytest.mark.anyio


def _auth(user: TestUser) -> dict[str, str]:
    return {"Authorization": f"Bearer {user.token}"}


def _kit_payload(name: str, **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": name,
        "colors": [
            {"hex": "#1a2b3c", "label": "Primary", "role": "primary"},
            {"hex": "#4d5e6f", "label": "   ", "role": "secondary"},
            {"hex": "#ffffff", "label": "Canvas", "role": "background"},
        ],
        "fonts": {
            "heading": {"family": "Playfair Display", "fallback": "serif"},
            "body": {"family": "Inter", "fallback": "sans-serif"},
        },
    }
    payload.update(overrides)
    return payload


async def test_create_brand_kit_normalizes_and_returns_empty_logos(
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    resp = await api.post(
        "/api/v1/brand-kits",
        headers=_auth(user_a),
        json=_kit_payload("  Studio Alpha  "),
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["name"] == "Studio Alpha"
    assert body["logos"] == []
    assert [c["hex"] for c in body["colors"]] == ["#1A2B3C", "#4D5E6F", "#FFFFFF"]
    assert body["colors"][1]["label"] is None
    assert body["fonts"]["heading"] == {"family": "Playfair Display", "fallback": "serif"}


async def test_create_list_get_update_delete(
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    created_ids: list[str] = []
    for idx in range(3):
        res = await api.post(
            "/api/v1/brand-kits",
            headers=_auth(user_a),
            json=_kit_payload(f"Kit {idx}"),
        )
        assert res.status_code == 201
        created_ids.append(res.json()["id"])
        await asyncio.sleep(0.01)

    page1 = await api.get("/api/v1/brand-kits?limit=2", headers=_auth(user_a))
    assert page1.status_code == 200
    body1 = page1.json()
    assert [item["id"] for item in body1["items"]] == [created_ids[2], created_ids[1]]
    assert body1["next_cursor"] is not None

    page2 = await api.get(
        f"/api/v1/brand-kits?limit=2&cursor={body1['next_cursor']}",
        headers=_auth(user_a),
    )
    assert page2.status_code == 200
    body2 = page2.json()
    assert [item["id"] for item in body2["items"]] == [created_ids[0]]
    assert body2["next_cursor"] is None

    target_id = created_ids[0]
    fetched = await api.get(f"/api/v1/brand-kits/{target_id}", headers=_auth(user_a))
    assert fetched.status_code == 200
    before_updated_at = fetched.json()["updated_at"]

    await asyncio.sleep(0.01)
    patched = await api.patch(
        f"/api/v1/brand-kits/{target_id}",
        headers=_auth(user_a),
        json={"name": "Kit Zero Updated"},
    )
    assert patched.status_code == 200
    assert patched.json()["name"] == "Kit Zero Updated"
    assert patched.json()["updated_at"] > before_updated_at

    deleted = await api.delete(f"/api/v1/brand-kits/{target_id}", headers=_auth(user_a))
    assert deleted.status_code == 204

    deleted_again = await api.delete(f"/api/v1/brand-kits/{target_id}", headers=_auth(user_a))
    assert deleted_again.status_code == 404
    assert deleted_again.json()["error"]["code"] == "brand_kit.not_found"


async def test_21st_kit_refused_and_list_20_latency(
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    for idx in range(20):
        res = await api.post(
            "/api/v1/brand-kits",
            headers=_auth(user_a),
            json=_kit_payload(f"Limit Kit {idx}"),
        )
        assert res.status_code == 201

    started = time.perf_counter()
    list_res = await api.get("/api/v1/brand-kits?limit=20", headers=_auth(user_a))
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    assert list_res.status_code == 200
    assert len(list_res.json()["items"]) == 20
    assert elapsed_ms < 1000.0, f"GET /brand-kits with 20 kits took {elapsed_ms:.1f} ms"

    res_21 = await api.post(
        "/api/v1/brand-kits",
        headers=_auth(user_a),
        json=_kit_payload("Limit Kit 21"),
    )
    assert res_21.status_code == 409
    assert res_21.json()["error"]["code"] == "brand_kit.limit_reached"


async def test_concurrent_creates_at_19_only_one_succeeds(
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    for idx in range(19):
        res = await api.post(
            "/api/v1/brand-kits",
            headers=_auth(user_a),
            json=_kit_payload(f"Concurrent Kit {idx}"),
        )
        assert res.status_code == 201

    r1, r2 = await asyncio.gather(
        api.post(
            "/api/v1/brand-kits",
            headers=_auth(user_a),
            json=_kit_payload("Race A"),
        ),
        api.post(
            "/api/v1/brand-kits",
            headers=_auth(user_a),
            json=_kit_payload("Race B"),
        ),
    )
    statuses = sorted([r1.status_code, r2.status_code])
    assert statuses == [201, 409]
    loser = r1 if r1.status_code == 409 else r2
    assert loser.json()["error"]["code"] == "brand_kit.limit_reached"

    listing = await api.get("/api/v1/brand-kits?limit=25", headers=_auth(user_a))
    assert listing.status_code == 200
    assert len(listing.json()["items"]) == 20


async def test_case_and_space_duplicate_refused(
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    first = await api.post(
        "/api/v1/brand-kits",
        headers=_auth(user_a),
        json=_kit_payload("Acme"),
    )
    assert first.status_code == 201

    dup_create = await api.post(
        "/api/v1/brand-kits",
        headers=_auth(user_a),
        json=_kit_payload(" acme "),
    )
    assert dup_create.status_code == 409
    assert dup_create.json()["error"]["code"] == "brand_kit.name_taken"
    assert "name" in dup_create.json()["error"]["details"]["fields"]

    second = await api.post(
        "/api/v1/brand-kits",
        headers=_auth(user_a),
        json=_kit_payload("Beta"),
    )
    assert second.status_code == 201
    beta_id = second.json()["id"]

    dup_patch = await api.patch(
        f"/api/v1/brand-kits/{beta_id}",
        headers=_auth(user_a),
        json={"name": " ACME "},
    )
    assert dup_patch.status_code == 409
    assert dup_patch.json()["error"]["code"] == "brand_kit.name_taken"
    assert "name" in dup_patch.json()["error"]["details"]["fields"]


async def test_other_user_gets_404(
    api: httpx.AsyncClient,
    user_a: TestUser,
    user_b: TestUser,
) -> None:
    created = await api.post(
        "/api/v1/brand-kits",
        headers=_auth(user_a),
        json=_kit_payload("Owner A Kit"),
    )
    assert created.status_code == 201
    kit_id = created.json()["id"]

    get_b = await api.get(f"/api/v1/brand-kits/{kit_id}", headers=_auth(user_b))
    assert get_b.status_code == 404
    assert get_b.json()["error"]["code"] == "brand_kit.not_found"

    patch_b = await api.patch(
        f"/api/v1/brand-kits/{kit_id}",
        headers=_auth(user_b),
        json={"name": "Hijacked"},
    )
    assert patch_b.status_code == 404
    assert patch_b.json()["error"]["code"] == "brand_kit.not_found"

    delete_b = await api.delete(f"/api/v1/brand-kits/{kit_id}", headers=_auth(user_b))
    assert delete_b.status_code == 404
    assert delete_b.json()["error"]["code"] == "brand_kit.not_found"

    still_a = await api.get(f"/api/v1/brand-kits/{kit_id}", headers=_auth(user_a))
    assert still_a.status_code == 200
    assert still_a.json()["name"] == "Owner A Kit"


async def test_delete_keeps_generation_snapshot(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    created = await api.post(
        "/api/v1/brand-kits",
        headers=_auth(user_a),
        json=_kit_payload("Snapshot Kit"),
    )
    assert created.status_code == 201
    kit = created.json()
    kit_id = kit["id"]

    gen_id = str(uuid4())
    snapshot_obj = {
        "id": kit_id,
        "name": kit["name"],
        "colors": kit["colors"],
        "fonts": kit["fonts"],
        "logos": [],
    }

    db = user_db_for(user_a.id, SecretStr(user_a.token), integration_settings)
    admin = admin_db(integration_settings)
    try:
        await (
            admin.table("generations")
            .insert(
                {
                    "id": gen_id,
                    "user_id": str(user_a.id),
                    "brand_kit_id": kit_id,
                    "brand_kit_snapshot": snapshot_obj,
                    "platform": "instagram",
                    "provider": "gemini",
                    "text_model": "gemini-3.5-flash-lite",
                    "brief": "Snapshot preservation integration test brief.",
                    "goal": "awareness",
                    "include_hashtags": True,
                    "output": "caption",
                    "prompt_version": "v1",
                    "status": "succeeded",
                }
            )
            .execute()
        )

        deleted = await api.delete(f"/api/v1/brand-kits/{kit_id}", headers=_auth(user_a))
        assert deleted.status_code == 204

        gen_resp = await db.table("generations").select("*").eq("id", gen_id).execute()
        assert len(gen_resp.data) == 1
        row = cast(dict[str, Any], gen_resp.data[0])
        assert row["brand_kit_id"] is None
        assert row["user_id"] == str(user_a.id)
        snap = cast(dict[str, Any], row["brand_kit_snapshot"])
        assert snap["name"] == "Snapshot Kit"
    finally:
        await admin.aclose()
        await db.aclose()


async def test_delete_removes_logo_objects(
    api: httpx.AsyncClient,
    user_a: TestUser,
    integration_settings: Settings,
) -> None:
    """FR-006: deleting a kit removes its logo files, not only the asset rows."""
    from app.storage import signing
    from tests.support.isolation import _PNG_1X1

    created = await api.post(
        "/api/v1/brand-kits", headers=_auth(user_a), json=_kit_payload("Logo Kit")
    )
    assert created.status_code == 201
    kit_id = created.json()["id"]
    path = f"{user_a.id}/brand-kits/{kit_id}/{uuid4()}.png"

    db = user_db_for(user_a.id, SecretStr(user_a.token), integration_settings)
    try:
        await signing.upload_object(
            integration_settings,
            "brand-assets",
            path,
            _PNG_1X1,
            "image/png",
        )
        await (
            db.table("brand_assets")
            .insert(
                {
                    "user_id": str(user_a.id),
                    "brand_kit_id": kit_id,
                    "kind": "primary",
                    "storage_path": path,
                    "mime_type": "image/png",
                    "width": 1,
                    "height": 1,
                    "byte_size": len(_PNG_1X1),
                }
            )
            .execute()
        )

        deleted = await api.delete(f"/api/v1/brand-kits/{kit_id}", headers=_auth(user_a))
        assert deleted.status_code == 204

        folder = path.rsplit("/", 1)[0]
        remaining = await db.storage.from_("brand-assets").list(folder)
        assert [obj for obj in remaining if obj.get("name") == path.rsplit("/", 1)[1]] == []
    finally:
        await db.aclose()
