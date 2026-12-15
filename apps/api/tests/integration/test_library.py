"""Integration tests for Content Library US1 listing, paging, and filtering (T009)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import httpx
import pytest

from app.config import Settings
from tests.integration.conftest import TestUser
from tests.support.content import admin_patch_content_item, seed_content_items

pytestmark = pytest.mark.anyio


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_list_pagination_45_items_and_empty_library(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
    user_b: TestUser,
) -> None:
    empty_res = await api.get("/api/v1/content", headers=_auth(user_b.token))
    assert empty_res.status_code == 200
    assert empty_res.json() == {"items": [], "next_cursor": None}

    seeded = await seed_content_items(
        user_a,
        45,
        settings=integration_settings,
        with_image=False,
    )
    assert len(seeded) == 45

    pages: list[list[dict[str, Any]]] = []
    cursor: str | None = None
    while True:
        params: dict[str, Any] = {}
        if cursor is not None:
            params["cursor"] = cursor
        resp = await api.get("/api/v1/content", headers=_auth(user_a.token), params=params)
        assert resp.status_code == 200
        body = resp.json()
        pages.append(body["items"])
        cursor = body["next_cursor"]
        if cursor is None:
            break

    assert [len(page) for page in pages] == [20, 20, 5]
    seen_ids = [item["id"] for page in pages for item in page]
    assert len(set(seen_ids)) == 45

    # User B still sees an empty library.
    b_res = await api.get("/api/v1/content", headers=_auth(user_b.token))
    assert b_res.status_code == 200
    assert b_res.json() == {"items": [], "next_cursor": None}


async def test_list_identical_created_at_tiebreaker(
    integration_settings: Settings,
    supabase_admin: httpx.AsyncClient,
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    same_ts = datetime(2026, 12, 10, 12, 0, 0, tzinfo=UTC)
    await seed_content_items(
        user_a,
        25,
        settings=integration_settings,
        supabase_admin=supabase_admin,
        created_at=same_ts,
        with_image=False,
    )

    collected_ids: list[str] = []
    cursor: str | None = None
    page_sizes: list[int] = []
    while True:
        params: dict[str, Any] = {"limit": 10}
        if cursor is not None:
            params["cursor"] = cursor
        resp = await api.get("/api/v1/content", headers=_auth(user_a.token), params=params)
        assert resp.status_code == 200
        body = resp.json()
        page_sizes.append(len(body["items"]))
        collected_ids.extend(item["id"] for item in body["items"])
        cursor = body["next_cursor"]
        if cursor is None:
            break

    assert page_sizes == [10, 10, 5]
    assert len(set(collected_ids)) == 25


async def test_list_filters_search_deleted_kit_and_caption_only(
    integration_settings: Settings,
    supabase_admin: httpx.AsyncClient,
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_res = await api.post(
        "/api/v1/brand-kits",
        headers=_auth(user_a.token),
        json={
            "name": "Winter Espresso",
            "colors": [{"hex": "#112233", "role": "primary"}],
            "fonts": {
                "heading": {"family": "Inter", "fallback": "sans-serif"},
                "body": {"family": "Inter", "fallback": "sans-serif"},
            },
        },
    )
    assert kit_res.status_code == 201
    kit = kit_res.json()
    kit_snapshot = {
        "id": kit["id"],
        "name": kit["name"],
        "colors": kit["colors"],
        "fonts": kit["fonts"],
        "logo_kinds": [],
        "_persisted": True,
    }
    other_kit_snapshot = {
        "id": str(uuid4()),
        "name": "Summer Tea",
        "colors": [{"hex": "#223344", "role": "primary"}],
        "fonts": kit["fonts"],
        "logo_kinds": [],
    }

    t1 = datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC)
    t2 = datetime(2026, 12, 2, 10, 0, 0, tzinfo=UTC)
    t3 = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)

    rows_50_pct = await seed_content_items(
        user_a,
        1,
        settings=integration_settings,
        supabase_admin=supabase_admin,
        platform="instagram",
        caption="50% off roasted beans",
        with_image=True,
        favorite=True,
        kit=kit_snapshot,
        created_at=t1,
    )
    await seed_content_items(
        user_a,
        1,
        settings=integration_settings,
        supabase_admin=supabase_admin,
        platform="instagram",
        caption="500 off bulk order",
        with_image=False,
        favorite=True,
        kit=kit_snapshot,
        created_at=t2,
    )
    await seed_content_items(
        user_a,
        1,
        settings=integration_settings,
        supabase_admin=supabase_admin,
        platform="facebook",
        caption="50% off weekend special",
        with_image=False,
        favorite=False,
        kit=other_kit_snapshot,
        created_at=t3,
    )
    # Also ensure caption-only item has null thumbnail_url.
    caption_only_res = await api.get(
        "/api/v1/content",
        headers=_auth(user_a.token),
        params={"platform": "facebook"},
    )
    assert caption_only_res.status_code == 200
    fb_items = caption_only_res.json()["items"]
    assert len(fb_items) == 1
    assert fb_items[0]["thumbnail_url"] is None
    assert fb_items[0]["brand_kit_name"] == "Summer Tea"

    # Delete the persisted Brand Kit; snapshot name & kit filter still work.
    del_kit = await api.delete(f"/api/v1/brand-kits/{kit['id']}", headers=_auth(user_a.token))
    assert del_kit.status_code == 204

    by_kit = await api.get(
        "/api/v1/content",
        headers=_auth(user_a.token),
        params={"brand_kit_id": kit["id"]},
    )
    assert by_kit.status_code == 200
    assert len(by_kit.json()["items"]) == 2
    assert all(item["brand_kit_name"] == "Winter Espresso" for item in by_kit.json()["items"])

    # Search literal 50% (must not match 500 off).
    by_q = await api.get("/api/v1/content", headers=_auth(user_a.token), params={"q": "50%"})
    assert by_q.status_code == 200
    assert {item["caption_preview"] for item in by_q.json()["items"]} == {
        "50% off roasted beans",
        "50% off weekend special",
    }

    # Combined filters AND together: favorite + platform + q.
    combined = await api.get(
        "/api/v1/content",
        headers=_auth(user_a.token),
        params={"favorite": "true", "platform": "instagram", "q": "50%"},
    )
    assert combined.status_code == 200
    assert [item["id"] for item in combined.json()["items"]] == [rows_50_pct[0]["id"]]
    assert combined.json()["items"][0]["thumbnail_url"] is not None

    # Date range: created_from inclusive, created_to exclusive.
    dated = await api.get(
        "/api/v1/content",
        headers=_auth(user_a.token),
        params={
            "created_from": t1.isoformat(),
            "created_to": t3.isoformat(),
        },
    )
    assert dated.status_code == 200
    assert len(dated.json()["items"]) == 2

    # Validation errors on bad filters and cursor.
    bad_range = await api.get(
        "/api/v1/content",
        headers=_auth(user_a.token),
        params={"created_from": t2.isoformat(), "created_to": t2.isoformat()},
    )
    assert bad_range.status_code == 422
    assert bad_range.json()["error"]["code"] == "validation.failed"
    assert "created_from" in bad_range.json()["error"]["details"]["fields"]
    assert "created_to" in bad_range.json()["error"]["details"]["fields"]

    bad_range_gt = await api.get(
        "/api/v1/content",
        headers=_auth(user_a.token),
        params={
            "created_from": (t2 + timedelta(hours=1)).isoformat(),
            "created_to": t2.isoformat(),
        },
    )
    assert bad_range_gt.status_code == 422
    assert bad_range_gt.json()["error"]["code"] == "validation.failed"

    short_q = await api.get("/api/v1/content", headers=_auth(user_a.token), params={"q": "a"})
    assert short_q.status_code == 422
    assert short_q.json()["error"]["code"] == "validation.failed"

    bad_cursor = await api.get(
        "/api/v1/content",
        headers=_auth(user_a.token),
        params={"cursor": "not-a-valid-cursor"},
    )
    assert bad_cursor.status_code == 400
    assert bad_cursor.json()["error"]["code"] == "pagination.invalid_cursor"
    _ = admin_patch_content_item


async def test_patch_caption_revert_validation_and_detail_download_name(
    integration_settings: Settings,
    supabase_admin: httpx.AsyncClient,
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    utc_created = datetime(2026, 12, 15, 22, 30, 0, tzinfo=UTC)
    [img_item] = await seed_content_items(
        user_a,
        1,
        settings=integration_settings,
        supabase_admin=supabase_admin,
        platform="instagram",
        caption="Original generated caption",
        with_image=True,
        created_at=utc_created,
    )
    [txt_item] = await seed_content_items(
        user_a,
        1,
        settings=integration_settings,
        supabase_admin=supabase_admin,
        platform="linkedin",
        caption="Caption only post",
        with_image=False,
        created_at=utc_created,
    )

    detail_img = await api.get(f"/api/v1/content/{img_item['id']}", headers=_auth(user_a.token))
    assert detail_img.status_code == 200
    assert "download=marketly-instagram-2026-12-15.png" in detail_img.json()["download_url"]

    detail_txt = await api.get(f"/api/v1/content/{txt_item['id']}", headers=_auth(user_a.token))
    assert detail_txt.status_code == 200
    assert detail_txt.json()["image_url"] is None
    assert detail_txt.json()["download_url"] is None

    # Edit caption and verify original_caption stays intact.
    edited = await api.patch(
        f"/api/v1/content/{img_item['id']}",
        headers=_auth(user_a.token),
        json={"caption": "  Updated caption text  "},
    )
    assert edited.status_code == 200
    assert edited.json()["caption"] == "Updated caption text"
    assert edited.json()["original_caption"] == "Original generated caption"

    got = await api.get(f"/api/v1/content/{img_item['id']}", headers=_auth(user_a.token))
    assert got.status_code == 200
    assert got.json()["caption"] == "Updated caption text"
    assert got.json()["original_caption"] == "Original generated caption"

    # Revert caption restores original_caption.
    reverted = await api.patch(
        f"/api/v1/content/{img_item['id']}",
        headers=_auth(user_a.token),
        json={"revert_caption": True},
    )
    assert reverted.status_code == 200
    assert reverted.json()["caption"] == "Original generated caption"
    assert reverted.json()["original_caption"] == "Original generated caption"

    # Invalid PATCH bodies -> 422.
    invalid_bodies: list[dict[str, Any]] = [
        {},
        {"caption": "x", "revert_caption": True},
        {"caption": "x", "is_favorite": True},
        {"revert_caption": True, "is_favorite": False},
        {"revert_caption": False},
        {"caption": ""},
        {"caption": "   "},
        {"caption": "a" * 2201},
    ]
    for payload in invalid_bodies:
        bad = await api.patch(
            f"/api/v1/content/{img_item['id']}",
            headers=_auth(user_a.token),
            json=payload,
        )
        assert bad.status_code == 422, f"Expected 422 for {payload!r}, got {bad.status_code}"
        assert bad.json()["error"]["code"] == "validation.failed"


async def test_favorite_delete_shared_image_fault_recovery_and_isolation(
    integration_settings: Settings,
    supabase_admin: httpx.AsyncClient,
    api: httpx.AsyncClient,
    user_a: TestUser,
    user_b: TestUser,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.generation.runner import UserGeneratedStorage
    from tests.support.content import admin_insert_content_item

    [item] = await seed_content_items(
        user_a,
        1,
        settings=integration_settings,
        supabase_admin=supabase_admin,
        platform="instagram",
        caption="Favorite and delete test item",
        with_image=True,
    )

    # Idempotent favorite PATCH twice -> both 200, favorite=true filter returns it.
    for _ in range(2):
        fav = await api.patch(
            f"/api/v1/content/{item['id']}",
            headers=_auth(user_a.token),
            json={"is_favorite": True},
        )
        assert fav.status_code == 200
        assert fav.json()["is_favorite"] is True

    fav_list = await api.get(
        "/api/v1/content",
        headers=_auth(user_a.token),
        params={"favorite": "true"},
    )
    assert fav_list.status_code == 200
    assert [row["id"] for row in fav_list.json()["items"]] == [item["id"]]

    # User B gets 404 content.not_found for GET, PATCH, DELETE; A's item stays unchanged.
    b_get = await api.get(f"/api/v1/content/{item['id']}", headers=_auth(user_b.token))
    assert b_get.status_code == 404
    b_patch = await api.patch(
        f"/api/v1/content/{item['id']}",
        headers=_auth(user_b.token),
        json={"caption": "Hijack"},
    )
    assert b_patch.status_code == 404
    assert b_patch.json()["error"]["code"] == "content.not_found"
    b_del = await api.delete(f"/api/v1/content/{item['id']}", headers=_auth(user_b.token))
    assert b_del.status_code == 404
    assert b_del.json()["error"]["code"] == "content.not_found"

    # Capture signed image URL before delete.
    before_detail = await api.get(f"/api/v1/content/{item['id']}", headers=_auth(user_a.token))
    assert before_detail.status_code == 200
    signed_image_url = before_detail.json()["image_url"]
    assert signed_image_url is not None

    # DELETE item -> 204, GET -> 404, signed URL now fails, DELETE twice -> 404.
    deleted = await api.delete(f"/api/v1/content/{item['id']}", headers=_auth(user_a.token))
    assert deleted.status_code == 204
    a_get_after = await api.get(f"/api/v1/content/{item['id']}", headers=_auth(user_a.token))
    assert a_get_after.status_code == 404
    a_del_again = await api.delete(f"/api/v1/content/{item['id']}", headers=_auth(user_a.token))
    assert a_del_again.status_code == 404
    async with httpx.AsyncClient(timeout=10.0) as dl:
        gone_img = await dl.get(signed_image_url)
    assert gone_img.status_code in {400, 404}

    # Shared image: two rows reference the same image_path; deleting one leaves the other working.
    [shared_1] = await seed_content_items(
        user_a,
        1,
        settings=integration_settings,
        supabase_admin=supabase_admin,
        platform="instagram",
        caption="Shared image owner",
        with_image=True,
    )
    shared_2 = await admin_insert_content_item(
        integration_settings,
        {
            "user_id": str(user_a.id),
            "generation_id": shared_1["generation_id"],
            "source_content_id": shared_1["id"],
            "platform": "instagram",
            "provider": "gemini",
            "text_model": "fake-text-gemini",
            "image_model": "fake-image-gemini",
            "caption": "Shared image child",
            "original_caption": "Shared image child",
            "hashtags": [],
            "image_path": shared_1["image_path"],
            "image_width": shared_1["image_width"],
            "image_height": shared_1["image_height"],
            "brand_kit_snapshot": shared_1["brand_kit_snapshot"],
            "is_favorite": False,
        },
        supabase_admin=supabase_admin,
    )
    del_shared = await api.delete(f"/api/v1/content/{shared_1['id']}", headers=_auth(user_a.token))
    assert del_shared.status_code == 204
    child_detail = await api.get(f"/api/v1/content/{shared_2['id']}", headers=_auth(user_a.token))
    assert child_detail.status_code == 200
    async with httpx.AsyncClient(timeout=10.0) as dl:
        still_ok = await dl.get(child_detail.json()["image_url"])
    assert still_ok.status_code == 200

    # Fault injection on storage removal during DELETE -> 204, entry pending, next list removes it.
    [fault_item] = await seed_content_items(
        user_a,
        1,
        settings=integration_settings,
        supabase_admin=supabase_admin,
        platform="facebook",
        caption="Fault injection item",
        with_image=True,
    )
    orig_remove = UserGeneratedStorage.remove

    async def fail_remove(self: UserGeneratedStorage, paths: list[str]) -> None:
        _ = (self, paths)
        raise RuntimeError("Injected storage failure")

    monkeypatch.setattr(UserGeneratedStorage, "remove", fail_remove)
    fault_del = await api.delete(f"/api/v1/content/{fault_item['id']}", headers=_auth(user_a.token))
    assert fault_del.status_code == 204

    pending_resp = await supabase_admin.get(
        "/rest/v1/generated_image_cleanup",
        params={"storage_path": f"eq.{fault_item['image_path']}"},
    )
    assert pending_resp.status_code == 200
    assert len(pending_resp.json()) == 1
    assert pending_resp.json()[0]["removed_at"] is None

    monkeypatch.setattr(UserGeneratedStorage, "remove", orig_remove)
    drain_list = await api.get("/api/v1/content", headers=_auth(user_a.token))
    assert drain_list.status_code == 200

    cleared_resp = await supabase_admin.get(
        "/rest/v1/generated_image_cleanup",
        params={"storage_path": f"eq.{fault_item['image_path']}"},
    )
    assert cleared_resp.status_code == 200
    assert cleared_resp.json()[0]["removed_at"] is not None
