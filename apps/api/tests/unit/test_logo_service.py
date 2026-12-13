"""Unit tests for logo upload/delete write order, error mapping, and read hydration (T013, T034)."""

from __future__ import annotations

import io
import logging
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import anyio.to_thread
import pytest
from fastapi import UploadFile
from PIL import Image

from app.config import Settings
from app.errors import (
    ASSET_NOT_FOUND,
    ASSET_TOO_LARGE,
    ASSET_UNSUPPORTED_TYPE,
    BRAND_KIT_NOT_FOUND,
    ApiError,
)
from app.images.sanitize import sanitize
from app.repositories.brand_assets import BrandAssetRepo
from app.repositories.brand_kits import BrandKitRepo
from app.schemas.brand_kits import LogoKind
from app.services.brand_kits import BrandKitService
from app.storage import signing

pytestmark = pytest.mark.anyio


def _make_settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="development",
        supabase_url="http://127.0.0.1:54321",  # type: ignore[arg-type]
        supabase_anon_key="anon-key",  # type: ignore[arg-type]
        supabase_service_role_key="service-role-key",  # type: ignore[arg-type]
        database_url="postgresql://postgres:postgres@127.0.0.1:54322/postgres",  # type: ignore[arg-type]
        cors_origins=["http://localhost:3000"],
        git_sha="logo-service-test",
    )


def _png_bytes(width: int = 32, height: int = 16) -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (width, height), (10, 20, 30, 255)).save(buf, format="PNG")
    return buf.getvalue()


class _FakeKitRepo:
    def __init__(
        self,
        kit_row: dict[str, Any] | None = None,
        *,
        events: list[str] | None = None,
    ) -> None:
        self.kit_row = kit_row
        self.calls: list[str] = []
        self.events = events

    async def get(self, kit_id: UUID) -> dict[str, Any] | None:
        self.calls.append("kit.get")
        if self.events is not None:
            self.events.append("kit.get")
        return self.kit_row

    async def list(self, limit: int, after: Any = None) -> list[dict[str, Any]]:
        self.calls.append("kit.list")
        return [self.kit_row] if self.kit_row is not None else []


class _FakeAssetRepo:
    def __init__(
        self,
        existing: dict[str, Any] | None = None,
        *,
        fail_upsert: bool = False,
        deleted_ok: bool = True,
        events: list[str] | None = None,
    ) -> None:
        self.existing = existing
        self.fail_upsert = fail_upsert
        self.deleted_ok = deleted_ok
        self.calls: list[str] = []
        self.events = events
        self.last_upsert: dict[str, Any] | None = None

    async def get(self, kit_id: UUID, kind: LogoKind) -> dict[str, Any] | None:
        self.calls.append("asset.get")
        if self.events is not None:
            self.events.append("asset.get")
        return self.existing

    async def upsert(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append("asset.upsert")
        if self.events is not None:
            self.events.append("asset.upsert")
        if self.fail_upsert:
            raise RuntimeError("db upsert failed")
        self.last_upsert = kwargs
        return {
            "id": str(uuid4()),
            "brand_kit_id": str(kwargs["kit_id"]),
            "kind": kwargs["kind"].value,
            "storage_path": kwargs["storage_path"],
            "mime_type": kwargs["mime_type"],
            "width": kwargs["width"],
            "height": kwargs["height"],
            "byte_size": kwargs["byte_size"],
        }

    async def delete(self, kit_id: UUID, kind: LogoKind) -> bool:
        self.calls.append("asset.delete")
        return self.deleted_ok

    async def list_for_kits(self, kit_ids: list[UUID]) -> list[dict[str, Any]]:
        self.calls.append("asset.list_for_kits")
        return [self.existing] if self.existing is not None else []


def _kit_row(kit_id: UUID, user_id: UUID) -> dict[str, Any]:
    now = datetime.now(UTC).isoformat()
    return {
        "id": str(kit_id),
        "user_id": str(user_id),
        "name": "Acme",
        "colors": [{"hex": "#112233", "role": "primary"}],
        "fonts": {
            "heading": {"family": "Inter", "fallback": "sans-serif"},
            "body": {"family": "Inter", "fallback": "sans-serif"},
        },
        "created_at": now,
        "updated_at": now,
    }


def _upload(data: bytes, filename: str = "logo.png") -> UploadFile:
    return UploadFile(file=io.BytesIO(data), filename=filename)


async def test_put_logo_write_order_and_thread_offload(monkeypatch: pytest.MonkeyPatch) -> None:
    user_id = uuid4()
    kit_id = uuid4()
    old_path = f"{user_id}/brand-kits/{kit_id}/old.png"
    events: list[str] = []
    kit_repo = _FakeKitRepo(_kit_row(kit_id, user_id), events=events)
    asset_repo = _FakeAssetRepo(
        existing={
            "id": str(uuid4()),
            "brand_kit_id": str(kit_id),
            "kind": "primary",
            "storage_path": old_path,
            "mime_type": "image/png",
            "width": 10,
            "height": 10,
            "byte_size": 100,
        },
        events=events,
    )

    uploaded_paths: list[str] = []
    removed_batches: list[list[str]] = []
    run_sync_funcs: list[Any] = []
    expires_at = datetime.now(UTC) + timedelta(seconds=600)

    orig_run_sync = anyio.to_thread.run_sync

    async def _spy_run_sync(func: Any, *args: Any, **kwargs: Any) -> Any:
        run_sync_funcs.append(func)
        if func is sanitize:
            events.append("sanitize")
        return await orig_run_sync(func, *args, **kwargs)

    async def _fake_upload(_s: Settings, _b: str, path: str, _data: bytes, _ct: str) -> None:
        events.append("storage.upload")
        uploaded_paths.append(path)

    async def _fake_remove(_s: Settings, _b: str, paths: list[str]) -> None:
        events.append("storage.remove")
        removed_batches.append(list(paths))

    async def _fake_signed_url(
        _s: Settings, _b: str, path: str, expires_in: int = 600
    ) -> tuple[str, datetime]:
        assert expires_in == 600
        events.append("storage.sign")
        return f"https://signed.test/{path}", expires_at

    monkeypatch.setattr(anyio.to_thread, "run_sync", _spy_run_sync)
    monkeypatch.setattr(signing, "upload_object", _fake_upload)
    monkeypatch.setattr(signing, "remove_objects", _fake_remove)
    monkeypatch.setattr(signing, "signed_url", _fake_signed_url)

    service = BrandKitService(
        cast(BrandKitRepo, kit_repo),
        asset_repo=cast(BrandAssetRepo, asset_repo),
        settings=_make_settings(),
        user_id=user_id,
    )
    out = await service.put_logo(kit_id, LogoKind.PRIMARY, _upload(_png_bytes(48, 24)))

    assert events == [
        "kit.get",
        "sanitize",
        "asset.get",
        "storage.upload",
        "asset.upsert",
        "storage.remove",
        "storage.sign",
    ]
    assert sanitize in run_sync_funcs
    assert len(uploaded_paths) == 1
    assert uploaded_paths[0].startswith(f"{user_id}/brand-kits/{kit_id}/")
    assert removed_batches == [[old_path]]
    assert out.kind == LogoKind.PRIMARY
    assert out.width == 48
    assert out.height == 24
    assert out.url == f"https://signed.test/{uploaded_paths[0]}"
    assert out.expires_at == expires_at


async def test_db_failure_removes_new_file(monkeypatch: pytest.MonkeyPatch) -> None:
    user_id = uuid4()
    kit_id = uuid4()
    kit_repo = _FakeKitRepo(_kit_row(kit_id, user_id))
    asset_repo = _FakeAssetRepo(existing=None, fail_upsert=True)

    uploaded_paths: list[str] = []
    removed_paths: list[str] = []

    async def _fake_upload(_s: Settings, _b: str, path: str, _data: bytes, _ct: str) -> None:
        uploaded_paths.append(path)

    async def _fake_remove(_s: Settings, _b: str, paths: list[str]) -> None:
        removed_paths.extend(paths)

    monkeypatch.setattr(signing, "upload_object", _fake_upload)
    monkeypatch.setattr(signing, "remove_objects", _fake_remove)

    service = BrandKitService(
        cast(BrandKitRepo, kit_repo),
        asset_repo=cast(BrandAssetRepo, asset_repo),
        settings=_make_settings(),
        user_id=user_id,
    )

    with pytest.raises(RuntimeError, match="db upsert failed"):
        await service.put_logo(kit_id, LogoKind.PRIMARY, _upload(_png_bytes()))

    assert len(uploaded_paths) == 1
    assert removed_paths == uploaded_paths


async def test_old_file_remove_failure_logs_and_succeeds(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    user_id = uuid4()
    kit_id = uuid4()
    kit_repo = _FakeKitRepo(_kit_row(kit_id, user_id))
    asset_repo = _FakeAssetRepo(existing={"storage_path": f"{user_id}/brand-kits/{kit_id}/old.png"})

    async def _fake_upload(*_a: Any, **_kw: Any) -> None:
        return None

    async def _failing_remove(*_a: Any, **_kw: Any) -> None:
        raise RuntimeError("storage delete glitch")

    async def _fake_sign(*_a: Any, **_kw: Any) -> tuple[str, datetime]:
        return "https://signed.test/new.png", datetime.now(UTC) + timedelta(seconds=600)

    monkeypatch.setattr(signing, "upload_object", _fake_upload)
    monkeypatch.setattr(signing, "remove_objects", _failing_remove)
    monkeypatch.setattr(signing, "signed_url", _fake_sign)

    service = BrandKitService(
        cast(BrandKitRepo, kit_repo),
        asset_repo=cast(BrandAssetRepo, asset_repo),
        settings=_make_settings(),
        user_id=user_id,
    )
    with caplog.at_level(logging.WARNING):
        out = await service.put_logo(kit_id, LogoKind.PRIMARY, _upload(_png_bytes()))

    assert out.url == "https://signed.test/new.png"
    assert any("old" in rec.message.lower() for rec in caplog.records)


async def test_nothing_uploaded_if_sanitize_or_size_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user_id = uuid4()
    kit_id = uuid4()
    kit_repo = _FakeKitRepo(_kit_row(kit_id, user_id))
    asset_repo = _FakeAssetRepo()

    upload_called = False

    async def _forbid_upload(*_a: Any, **_kw: Any) -> None:
        nonlocal upload_called
        upload_called = True

    monkeypatch.setattr(signing, "upload_object", _forbid_upload)

    service = BrandKitService(
        cast(BrandKitRepo, kit_repo),
        asset_repo=cast(BrandAssetRepo, asset_repo),
        settings=_make_settings(),
        user_id=user_id,
    )

    with pytest.raises(ApiError) as exc_bad_type:
        await service.put_logo(kit_id, LogoKind.ICON, _upload(b"<svg></svg>"))
    assert exc_bad_type.value.status == 415
    assert exc_bad_type.value.code == ASSET_UNSUPPORTED_TYPE

    with pytest.raises(ApiError) as exc_too_big:
        await service.put_logo(kit_id, LogoKind.ICON, _upload(b"x" * (5 * 1024 * 1024 + 1)))
    assert exc_too_big.value.status == 413
    assert exc_too_big.value.code == ASSET_TOO_LARGE
    assert upload_called is False


async def test_delete_logo_missing_kit_and_missing_asset() -> None:
    user_id = uuid4()
    kit_id = uuid4()

    missing_kit_service = BrandKitService(
        cast(BrandKitRepo, _FakeKitRepo(None)),
        asset_repo=cast(BrandAssetRepo, _FakeAssetRepo()),
        settings=_make_settings(),
        user_id=user_id,
    )
    with pytest.raises(ApiError) as exc_kit:
        await missing_kit_service.delete_logo(kit_id, LogoKind.PRIMARY)
    assert exc_kit.value.status == 404
    assert exc_kit.value.code == BRAND_KIT_NOT_FOUND

    missing_asset_service = BrandKitService(
        cast(BrandKitRepo, _FakeKitRepo(_kit_row(kit_id, user_id))),
        asset_repo=cast(BrandAssetRepo, _FakeAssetRepo(existing=None)),
        settings=_make_settings(),
        user_id=user_id,
    )
    with pytest.raises(ApiError) as exc_asset:
        await missing_asset_service.delete_logo(kit_id, LogoKind.PRIMARY)
    assert exc_asset.value.status == 404
    assert exc_asset.value.code == ASSET_NOT_FOUND
