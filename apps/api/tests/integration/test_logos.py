"""Integration tests for Brand Kit logo uploads, refusals, privacy, and expiry (T014-T027)."""

from __future__ import annotations

import asyncio
import contextlib
import io
from uuid import UUID, uuid4

import httpx
import pytest
from PIL import Image
from pydantic import SecretStr
from storage3.exceptions import StorageApiError

from app.config import Settings
from app.db.user_db import user_db_for
from app.repositories.brand_assets import BrandAssetRepo
from app.schemas.brand_kits import LogoKind
from app.storage import signing
from tests.integration.conftest import TestUser

pytestmark = pytest.mark.anyio


def _auth(user: TestUser) -> dict[str, str]:
    return {"Authorization": f"Bearer {user.token}"}


def _make_png(
    width: int = 32, height: int = 24, *, color: tuple[int, ...] = (20, 90, 180, 255)
) -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


async def _create_kit(api: httpx.AsyncClient, user: TestUser, name: str = "Logo Test Kit") -> str:
    res = await api.post(
        "/api/v1/brand-kits",
        headers=_auth(user),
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


async def _list_kit_folder(
    integration_settings: Settings,
    user: TestUser,
    kit_id: str,
) -> list[str]:
    db = user_db_for(user.id, SecretStr(user.token), integration_settings)
    try:
        entries = await db.storage.from_("brand-assets").list(f"{user.id}/brand-kits/{kit_id}")
        return [str(e["name"]) for e in entries if e.get("id") and e.get("name")]
    finally:
        await db.aclose()


async def test_png_upload_previewable_and_ordered(
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)

    # Upload in reverse order (icon, light, primary) and verify read order is primary, light, icon.
    for kind, size in (("icon", (20, 20)), ("light", (40, 20)), ("primary", (64, 32))):
        put_res = await api.put(
            f"/api/v1/brand-kits/{kit_id}/logos/{kind}",
            headers=_auth(user_a),
            files={"file": (f"{kind}.png", _make_png(*size), "image/png")},
        )
        assert put_res.status_code == 200
        body = put_res.json()
        assert body["kind"] == kind
        assert (body["width"], body["height"]) == size
        assert body["mime_type"] == "image/png"

        async with httpx.AsyncClient(timeout=10.0) as dl:
            img_res = await dl.get(body["url"])
        assert img_res.status_code == 200
        reopened = Image.open(io.BytesIO(img_res.content))
        assert reopened.size == size

    get_res = await api.get(f"/api/v1/brand-kits/{kit_id}", headers=_auth(user_a))
    assert get_res.status_code == 200
    assert [logo["kind"] for logo in get_res.json()["logos"]] == ["primary", "light", "icon"]

    list_res = await api.get("/api/v1/brand-kits?limit=20", headers=_auth(user_a))
    assert list_res.status_code == 200
    matched = [item for item in list_res.json()["items"] if item["id"] == kit_id]
    assert len(matched) == 1
    assert [logo["kind"] for logo in matched[0]["logos"]] == ["primary", "light", "icon"]


async def test_replace_primary_removes_old_file(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)

    first = await api.put(
        f"/api/v1/brand-kits/{kit_id}/logos/primary",
        headers=_auth(user_a),
        files={"file": ("v1.png", _make_png(30, 30), "image/png")},
    )
    assert first.status_code == 200
    files_after_first = await _list_kit_folder(integration_settings, user_a, kit_id)
    assert len(files_after_first) == 1

    second = await api.put(
        f"/api/v1/brand-kits/{kit_id}/logos/primary",
        headers=_auth(user_a),
        files={"file": ("v2.png", _make_png(50, 25), "image/png")},
    )
    assert second.status_code == 200
    files_after_second = await _list_kit_folder(integration_settings, user_a, kit_id)
    assert len(files_after_second) == 1
    assert files_after_second[0] != files_after_first[0]
    assert (second.json()["width"], second.json()["height"]) == (50, 25)


async def test_remove_logo_deletes_row_and_file(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)

    put_res = await api.put(
        f"/api/v1/brand-kits/{kit_id}/logos/primary",
        headers=_auth(user_a),
        files={"file": ("logo.png", _make_png(), "image/png")},
    )
    assert put_res.status_code == 200
    assert len(await _list_kit_folder(integration_settings, user_a, kit_id)) == 1

    del_res = await api.delete(
        f"/api/v1/brand-kits/{kit_id}/logos/primary",
        headers=_auth(user_a),
    )
    assert del_res.status_code == 204
    assert await _list_kit_folder(integration_settings, user_a, kit_id) == []

    kit_res = await api.get(f"/api/v1/brand-kits/{kit_id}", headers=_auth(user_a))
    assert kit_res.status_code == 200
    assert kit_res.json()["logos"] == []

    del_missing = await api.delete(
        f"/api/v1/brand-kits/{kit_id}/logos/primary",
        headers=_auth(user_a),
    )
    assert del_missing.status_code == 404
    assert del_missing.json()["error"]["code"] == "asset.not_found"


async def test_kit_delete_removes_files(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)
    for kind in ("primary", "icon"):
        res = await api.put(
            f"/api/v1/brand-kits/{kit_id}/logos/{kind}",
            headers=_auth(user_a),
            files={"file": (f"{kind}.png", _make_png(), "image/png")},
        )
        assert res.status_code == 200

    assert len(await _list_kit_folder(integration_settings, user_a, kit_id)) == 2
    del_res = await api.delete(f"/api/v1/brand-kits/{kit_id}", headers=_auth(user_a))
    assert del_res.status_code == 204
    assert await _list_kit_folder(integration_settings, user_a, kit_id) == []


async def test_6mb_png_413(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)
    oversized = b"\x89PNG\r\n\x1a\n" + (b"\x00" * (5 * 1024 * 1024 + 50))
    res = await api.put(
        f"/api/v1/brand-kits/{kit_id}/logos/primary",
        headers=_auth(user_a),
        files={"file": ("huge.png", oversized, "image/png")},
    )
    assert res.status_code == 413
    assert res.json()["error"]["code"] == "asset.too_large"
    assert await _list_kit_folder(integration_settings, user_a, kit_id) == []


async def test_4097px_413(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)
    res = await api.put(
        f"/api/v1/brand-kits/{kit_id}/logos/primary",
        headers=_auth(user_a),
        files={"file": ("wide.png", _make_png(4097, 8), "image/png")},
    )
    assert res.status_code == 413
    assert res.json()["error"]["code"] == "asset.too_large"
    assert await _list_kit_folder(integration_settings, user_a, kit_id) == []


async def test_content_length_over_6mb_413_before_parse(
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)
    headers = {**_auth(user_a), "Content-Length": str(6 * 1024 * 1024 + 1)}
    res = await api.put(
        f"/api/v1/brand-kits/{kit_id}/logos/primary",
        headers=headers,
        content=b"small",
    )
    assert res.status_code == 413
    assert res.json()["error"]["code"] == "asset.too_large"


async def test_elf_renamed_png_415(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)
    elf = b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 64
    res = await api.put(
        f"/api/v1/brand-kits/{kit_id}/logos/primary",
        headers=_auth(user_a),
        files={"file": ("evil.png", elf, "image/png")},
    )
    assert res.status_code == 415
    assert res.json()["error"]["code"] == "asset.unsupported_type"
    assert await _list_kit_folder(integration_settings, user_a, kit_id) == []


async def test_svg_415(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    res = await api.put(
        f"/api/v1/brand-kits/{kit_id}/logos/primary",
        headers=_auth(user_a),
        files={"file": ("logo.svg", svg, "image/svg+xml")},
    )
    assert res.status_code == 415
    assert res.json()["error"]["code"] == "asset.unsupported_type"
    assert await _list_kit_folder(integration_settings, user_a, kit_id) == []


async def test_truncated_png_415(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)
    truncated = _make_png(64, 64)[:40]
    res = await api.put(
        f"/api/v1/brand-kits/{kit_id}/logos/primary",
        headers=_auth(user_a),
        files={"file": ("broken.png", truncated, "image/png")},
    )
    assert res.status_code == 415
    assert res.json()["error"]["code"] == "asset.unsupported_type"
    assert await _list_kit_folder(integration_settings, user_a, kit_id) == []


async def test_gps_exif_stripped(
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)
    img = Image.new("RGB", (40, 24), (100, 150, 200))
    exif = Image.Exif()
    exif[0x8825] = {1: "N", 2: (37, 0, 0)}  # GPSInfo
    icc = b"fake-icc-profile"
    xmp = b"<x:xmpmeta>gps-secret</x:xmpmeta>"
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes(), icc_profile=icc, xmp=xmp)

    res = await api.put(
        f"/api/v1/brand-kits/{kit_id}/logos/icon",
        headers=_auth(user_a),
        files={"file": ("photo.jpg", buf.getvalue(), "image/jpeg")},
    )
    assert res.status_code == 200

    async with httpx.AsyncClient(timeout=10.0) as dl:
        stored = await dl.get(res.json()["url"])
    assert stored.status_code == 200
    reopened = Image.open(io.BytesIO(stored.content))
    assert len(reopened.getexif()) == 0
    assert "xmp" not in reopened.info
    assert reopened.info.get("icc_profile") == icc


async def test_other_user_404_via_api_and_storage(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
    user_b: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)
    put_a = await api.put(
        f"/api/v1/brand-kits/{kit_id}/logos/primary",
        headers=_auth(user_a),
        files={"file": ("logo.png", _make_png(), "image/png")},
    )
    assert put_a.status_code == 200

    put_b = await api.put(
        f"/api/v1/brand-kits/{kit_id}/logos/primary",
        headers=_auth(user_b),
        files={"file": ("evil.png", _make_png(), "image/png")},
    )
    assert put_b.status_code == 404
    assert put_b.json()["error"]["code"] == "brand_kit.not_found"

    del_b = await api.delete(
        f"/api/v1/brand-kits/{kit_id}/logos/primary",
        headers=_auth(user_b),
    )
    assert del_b.status_code == 404
    assert del_b.json()["error"]["code"] == "brand_kit.not_found"

    # Direct Storage read as user B must fail.
    db_a = user_db_for(user_a.id, SecretStr(user_a.token), integration_settings)
    try:
        row = await BrandAssetRepo(db_a, user_a.id).get(UUID(kit_id), LogoKind.PRIMARY)
        assert row is not None
        storage_path = str(row["storage_path"])
    finally:
        await db_a.aclose()

    base_url = str(integration_settings.supabase_url).rstrip("/")
    anon_key = integration_settings.supabase_anon_key.get_secret_value()
    async with httpx.AsyncClient(timeout=10.0) as client:
        direct_b = await client.get(
            f"{base_url}/storage/v1/object/authenticated/brand-assets/{storage_path}",
            headers={"apikey": anon_key, "Authorization": f"Bearer {user_b.token}"},
        )
    assert direct_b.status_code in (400, 403, 404)


async def test_signed_url_expires(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)
    put_a = await api.put(
        f"/api/v1/brand-kits/{kit_id}/logos/primary",
        headers=_auth(user_a),
        files={"file": ("logo.png", _make_png(), "image/png")},
    )
    assert put_a.status_code == 200

    db_a = user_db_for(user_a.id, SecretStr(user_a.token), integration_settings)
    try:
        row = await BrandAssetRepo(db_a, user_a.id).get(UUID(kit_id), LogoKind.PRIMARY)
        assert row is not None
        storage_path = str(row["storage_path"])
    finally:
        await db_a.aclose()

    short_url, _ = await signing.signed_url(
        integration_settings,
        "brand-assets",
        storage_path,
        expires_in=1,
    )
    async with httpx.AsyncClient(timeout=10.0) as client:
        immediate = await client.get(short_url)
        assert immediate.status_code == 200
        await asyncio.sleep(2.1)
        expired = await client.get(short_url)
        assert expired.status_code == 400


async def test_browser_direct_upload_refused(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)
    put_a = await api.put(
        f"/api/v1/brand-kits/{kit_id}/logos/primary",
        headers=_auth(user_a),
        files={"file": ("logo.png", _make_png(), "image/png")},
    )
    assert put_a.status_code == 200

    db_a = user_db_for(user_a.id, SecretStr(user_a.token), integration_settings)
    try:
        row = await BrandAssetRepo(db_a, user_a.id).get(UUID(kit_id), LogoKind.PRIMARY)
        assert row is not None
        existing_path = str(row["storage_path"])

        with pytest.raises(StorageApiError):
            await db_a.storage.from_("brand-assets").upload(
                f"{user_a.id}/brand-kits/{kit_id}/direct.png",
                _make_png(),
                {"content-type": "image/png"},
            )

        # Deleting directly with user token must also fail or leave the object intact.
        with contextlib.suppress(StorageApiError):
            await db_a.storage.from_("brand-assets").remove([existing_path])
        remaining = await _list_kit_folder(integration_settings, user_a, kit_id)
        assert len(remaining) == 1
    finally:
        await db_a.aclose()


async def _queue(integration_settings: Settings, user: TestUser, kit_id: str) -> dict[str, bool]:
    """The kit's cleanup queue as {path: removed?}, read with the user's own token (RLS)."""
    db = user_db_for(user.id, SecretStr(user.token), integration_settings)
    try:
        resp = await (
            db.table("brand_asset_cleanup")
            .select("storage_path, removed_at")
            .eq("brand_kit_id", kit_id)
            .execute()
        )
        return {str(r["storage_path"]): r["removed_at"] is not None for r in resp.data}
    finally:
        await db.aclose()


async def test_replace_queues_the_old_file_and_marks_it_removed(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)
    for name in ("v1.png", "v2.png"):
        res = await api.put(
            f"/api/v1/brand-kits/{kit_id}/logos/primary",
            headers=_auth(user_a),
            files={"file": (name, _make_png(), "image/png")},
        )
        assert res.status_code == 200

    queue = await _queue(integration_settings, user_a, kit_id)
    assert len(queue) == 1
    assert list(queue.values()) == [True]
    (old_path,) = queue

    # A direct PostgREST write can't put the displaced file back on any slot.
    db = user_db_for(user_a.id, SecretStr(user_a.token), integration_settings)
    try:
        with pytest.raises(Exception, match="retired"):
            await (
                db.table("brand_assets")
                .update({"storage_path": old_path})
                .eq("brand_kit_id", kit_id)
                .eq("kind", "primary")
                .execute()
            )
    finally:
        await db.aclose()


async def test_logo_delete_retry_finishes_cleanup_after_a_lost_response(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    """The row delete committed but the request never reached Storage: the retry's 404 still
    removes the file, because the database queued it with the delete."""
    kit_id = await _create_kit(api, user_a)
    put_res = await api.put(
        f"/api/v1/brand-kits/{kit_id}/logos/primary",
        headers=_auth(user_a),
        files={"file": ("logo.png", _make_png(), "image/png")},
    )
    assert put_res.status_code == 200

    repo_db = user_db_for(user_a.id, SecretStr(user_a.token), integration_settings)
    try:
        assert await BrandAssetRepo(repo_db, user_a.id).delete(UUID(kit_id), LogoKind.PRIMARY)
    finally:
        await repo_db.aclose()
    assert len(await _list_kit_folder(integration_settings, user_a, kit_id)) == 1

    retry = await api.delete(f"/api/v1/brand-kits/{kit_id}/logos/primary", headers=_auth(user_a))
    assert retry.status_code == 404
    assert retry.json()["error"]["code"] == "asset.not_found"
    assert await _list_kit_folder(integration_settings, user_a, kit_id) == []
    assert list((await _queue(integration_settings, user_a, kit_id)).values()) == [True]


async def test_deleted_kit_id_is_tombstoned_and_cannot_be_reused(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)
    assert (
        await api.delete(f"/api/v1/brand-kits/{kit_id}", headers=_auth(user_a))
    ).status_code == 204

    again = await api.delete(f"/api/v1/brand-kits/{kit_id}", headers=_auth(user_a))
    assert again.status_code == 404
    never = await api.delete(f"/api/v1/brand-kits/{uuid4()}", headers=_auth(user_a))
    assert never.status_code == 404

    db = user_db_for(user_a.id, SecretStr(user_a.token), integration_settings)
    try:
        with pytest.raises(Exception, match="cannot be reused"):
            await (
                db.table("brand_kits")
                .insert(
                    {
                        "id": kit_id,
                        "user_id": str(user_a.id),
                        "name": f"Reborn {uuid4().hex[:6]}",
                        "colors": [{"hex": "#112233", "role": "primary"}],
                        "fonts": {
                            "heading": {"family": "Inter", "fallback": "sans-serif"},
                            "body": {"family": "Inter", "fallback": "sans-serif"},
                        },
                    }
                )
                .execute()
            )
    finally:
        await db.aclose()
