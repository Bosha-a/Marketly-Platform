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
    """In-memory ``(kit, kind)`` slot with the repo's insert / compare-and-swap / delete API."""

    def __init__(
        self,
        existing: dict[str, Any] | None = None,
        *,
        fail_upsert: bool = False,
        commit_then_fail: bool = False,
        fail_get_after_write: bool = False,
        races: int = 0,
        events: list[str] | None = None,
    ) -> None:
        self.existing = existing
        self.fail_upsert = fail_upsert
        self.commit_then_fail = commit_then_fail
        self.fail_get_after_write = fail_get_after_write
        self.races = races
        self.pending_fields: dict[str, Any] | None = None
        self.calls: list[str] = []
        self.events = events
        self.last_upsert: dict[str, Any] | None = None
        self._wrote = False
        # The database's cleanup queue: path -> removed?
        self.retired: dict[str, bool] = {}
        self.in_flight_commit = False

    def _retire(self, path: str) -> None:
        self.retired.setdefault(path, False)

    def _log(self, name: str) -> None:
        self.calls.append(name)
        if self.events is not None:
            self.events.append(name)

    async def get(self, kit_id: UUID, kind: LogoKind) -> dict[str, Any] | None:
        self._log("asset.get")
        if self._wrote and self.fail_get_after_write:
            raise RuntimeError("db unreachable")
        return self.existing

    def _write(self, fields: dict[str, Any]) -> None:
        self._wrote = True
        self.pending_fields = {"brand_kit_id": str(fields["kit_id"]), "kind": fields["kind"].value}
        if fields["storage_path"] in self.retired:
            raise RuntimeError("path is retired")
        if self.fail_upsert:
            raise RuntimeError("db upsert failed")
        if self.existing is not None and self.existing.get("storage_path"):
            self._retire(str(self.existing["storage_path"]))
        row = {
            "id": str(uuid4()),
            "brand_kit_id": str(fields["kit_id"]),
            "kind": fields["kind"].value,
            "storage_path": fields["storage_path"],
            "mime_type": fields["mime_type"],
            "width": fields["width"],
            "height": fields["height"],
            "byte_size": fields["byte_size"],
        }
        self.existing = row
        self.last_upsert = fields
        if self.commit_then_fail:
            raise RuntimeError("response lost after commit")

    async def insert(self, **fields: Any) -> bool:
        self._log("asset.upsert")
        if self.existing is not None and not self.fail_upsert:
            return False
        self._write(fields)
        return True

    async def replace(self, *, expected_path: str, **fields: Any) -> bool:
        self._log("asset.upsert")
        if self.races > 0:
            self.races -= 1
            assert self.existing is not None
            folder = str(self.existing["storage_path"]).rsplit("/", 1)[0]
            self._retire(str(self.existing["storage_path"]))  # the racer displaced it
            self.existing = {**self.existing, "storage_path": f"{folder}/racer-{self.races}.png"}
            return False
        if self.existing is None or self.existing["storage_path"] != expected_path:
            return False
        self._write(fields)
        return True

    async def delete(self, kit_id: UUID, kind: LogoKind) -> str | None:
        self._log("asset.delete")
        if self.existing is None:
            return None
        path = str(self.existing["storage_path"])
        self.existing = None
        self._retire(path)
        return path

    async def retire_unused_path(self, kit_id: UUID, path: str) -> bool:
        self._log("asset.retire")
        if self.in_flight_commit:
            # The timed-out write finishes under the fence's lock before the fence decides.
            self.in_flight_commit = False
            assert self.pending_fields is not None
            self.existing = {**self.pending_fields, "storage_path": path}
        if self.existing is not None and self.existing.get("storage_path") == path:
            return False
        self._retire(path)
        return True

    async def pending_cleanup(self, kit_id: UUID) -> list[str]:
        self._log("asset.pending")
        return [path for path, removed in self.retired.items() if not removed]

    async def finish_cleanup(self, paths: list[str]) -> None:
        self._log("asset.finish")
        for path in paths:
            self.retired[path] = True

    async def list_for_kits(self, kit_ids: list[UUID]) -> list[dict[str, Any]]:
        self._log("asset.list_for_kits")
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
        "storage.upload",
        "asset.get",
        "asset.upsert",
        "asset.pending",
        "storage.remove",
        "asset.finish",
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
    assert any("still pending" in rec.message for rec in caplog.records)
    # The displaced file stays queued, so the next request on this kit retries it.
    assert asset_repo.retired == {f"{user_id}/brand-kits/{kit_id}/old.png": False}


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


def _service(kit_repo: Any, asset_repo: Any, user_id: UUID) -> BrandKitService:
    return BrandKitService(
        cast(BrandKitRepo, kit_repo),
        asset_repo=cast(BrandAssetRepo, asset_repo),
        settings=_make_settings(),
        user_id=user_id,
    )


def _patch_storage(monkeypatch: pytest.MonkeyPatch) -> tuple[list[str], list[str]]:
    uploaded: list[str] = []
    removed: list[str] = []

    async def _upload(_s: Settings, _b: str, path: str, _d: bytes, _ct: str) -> None:
        uploaded.append(path)

    async def _remove(_s: Settings, _b: str, paths: list[str]) -> None:
        removed.extend(paths)

    async def _sign(
        _s: Settings, _b: str, path: str, expires_in: int = 600
    ) -> tuple[str, datetime]:
        return f"https://signed.test/{path}", datetime.now(UTC) + timedelta(seconds=expires_in)

    monkeypatch.setattr(signing, "upload_object", _upload)
    monkeypatch.setattr(signing, "remove_objects", _remove)
    monkeypatch.setattr(signing, "signed_url", _sign)
    return uploaded, removed


async def test_write_committed_despite_error_keeps_new_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A lost response after commit must not delete the file the committed row names."""
    user_id, kit_id = uuid4(), uuid4()
    uploaded, removed = _patch_storage(monkeypatch)
    asset_repo = _FakeAssetRepo(existing=None, commit_then_fail=True)

    out = await _service(_FakeKitRepo(_kit_row(kit_id, user_id)), asset_repo, user_id).put_logo(
        kit_id, LogoKind.PRIMARY, _upload(_png_bytes())
    )

    assert removed == []
    assert asset_repo.existing is not None
    assert asset_repo.existing["storage_path"] == uploaded[0]
    assert out.url.endswith(uploaded[0])


async def test_unknown_commit_state_keeps_new_file_and_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user_id, kit_id = uuid4(), uuid4()
    _uploaded, removed = _patch_storage(monkeypatch)
    asset_repo = _FakeAssetRepo(existing=None, fail_upsert=True)

    async def _fence_unreachable(_kit_id: UUID, _path: str) -> bool:
        raise TimeoutError("database unreachable")

    asset_repo.retire_unused_path = _fence_unreachable  # type: ignore[method-assign]

    with pytest.raises(RuntimeError, match="db upsert failed"):
        await _service(_FakeKitRepo(_kit_row(kit_id, user_id)), asset_repo, user_id).put_logo(
            kit_id, LogoKind.PRIMARY, _upload(_png_bytes())
        )
    assert removed == []


async def test_concurrent_replace_removes_exactly_the_displaced_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Another PUT swaps the slot between our read and our write: we swap against its file
    and remove that one, never the file we first read (which the racer already removed)."""
    user_id, kit_id = uuid4(), uuid4()
    uploaded, removed = _patch_storage(monkeypatch)
    first = f"{user_id}/brand-kits/{kit_id}/first.png"
    asset_repo = _FakeAssetRepo(existing={"storage_path": first}, races=1)

    await _service(_FakeKitRepo(_kit_row(kit_id, user_id)), asset_repo, user_id).put_logo(
        kit_id, LogoKind.PRIMARY, _upload(_png_bytes())
    )

    # Both files that left the slot are removed (the one we first read was displaced by the
    # racer, the racer's by us); the file the slot now names never is.
    racer = f"{user_id}/brand-kits/{kit_id}/racer-0.png"
    assert sorted(removed) == sorted([first, racer])
    assert asset_repo.existing is not None
    assert asset_repo.existing["storage_path"] == uploaded[0]
    assert uploaded[0] not in removed


async def test_delete_logo_removes_the_path_of_the_row_it_deleted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user_id, kit_id = uuid4(), uuid4()
    _uploaded, removed = _patch_storage(monkeypatch)
    current = f"{user_id}/brand-kits/{kit_id}/current.png"
    asset_repo = _FakeAssetRepo(existing={"storage_path": current})

    await _service(_FakeKitRepo(_kit_row(kit_id, user_id)), asset_repo, user_id).delete_logo(
        kit_id, LogoKind.PRIMARY
    )

    assert asset_repo.calls == ["asset.delete", "asset.pending", "asset.finish"]
    assert removed == [current]


async def test_kit_read_survives_a_storage_outage(monkeypatch: pytest.MonkeyPatch) -> None:
    user_id, kit_id = uuid4(), uuid4()
    path = f"{user_id}/brand-kits/{kit_id}/logo.png"
    asset_repo = _FakeAssetRepo(
        existing={
            "id": str(uuid4()),
            "brand_kit_id": str(kit_id),
            "kind": "primary",
            "storage_path": path,
            "mime_type": "image/png",
            "width": 10,
            "height": 10,
        }
    )

    async def _down(*_a: Any, **_kw: Any) -> dict[str, tuple[str, datetime]]:
        raise RuntimeError("storage down")

    monkeypatch.setattr(signing, "signed_urls", _down)
    kit = await _service(_FakeKitRepo(_kit_row(kit_id, user_id)), asset_repo, user_id).get(kit_id)
    assert kit.id == kit_id
    assert kit.logos == []


async def test_kit_read_skips_only_the_logo_that_cannot_be_signed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user_id, kit_id = uuid4(), uuid4()
    good = f"{user_id}/brand-kits/{kit_id}/good.png"
    rows = [
        {
            "id": "a",
            "brand_kit_id": str(kit_id),
            "kind": "primary",
            "storage_path": good,
            "mime_type": "image/png",
            "width": 10,
            "height": 10,
        },
        {
            "id": "b",
            "brand_kit_id": str(kit_id),
            "kind": "light",
            "storage_path": f"{user_id}/brand-kits/{kit_id}/missing.png",
            "mime_type": "image/png",
            "width": 10,
            "height": 10,
        },
        {
            "id": "c",
            "brand_kit_id": str(kit_id),
            "kind": "icon",
            "storage_path": "not-a-uuid/x.png",
            "mime_type": "image/png",
            "width": 10,
            "height": 10,
        },
    ]
    asset_repo = _FakeAssetRepo()

    async def _list(_ids: list[UUID]) -> list[dict[str, Any]]:
        return rows

    asset_repo.list_for_kits = _list  # type: ignore[method-assign]
    signed_paths: list[list[str]] = []

    async def _sign_some(
        _s: Settings, _b: str, paths: list[str], expires_in: int = 600
    ) -> dict[str, tuple[str, datetime]]:
        signed_paths.append(list(paths))
        return {good: ("https://signed.test/good", datetime.now(UTC))}

    monkeypatch.setattr(signing, "signed_urls", _sign_some)
    kit = await _service(_FakeKitRepo(_kit_row(kit_id, user_id)), asset_repo, user_id).get(kit_id)

    assert [logo.kind for logo in kit.logos] == [LogoKind.PRIMARY]
    assert signed_paths == [[good, f"{user_id}/brand-kits/{kit_id}/missing.png"]]


async def test_timed_out_write_that_commits_under_the_fence_keeps_its_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The write's response is lost and it is still running: the fence waits for it, sees the
    row name the file, and the request succeeds without removing anything."""
    user_id, kit_id = uuid4(), uuid4()
    uploaded, removed = _patch_storage(monkeypatch)
    asset_repo = _FakeAssetRepo(existing=None, fail_upsert=True)
    asset_repo.in_flight_commit = True

    out = await _service(_FakeKitRepo(_kit_row(kit_id, user_id)), asset_repo, user_id).put_logo(
        kit_id, LogoKind.PRIMARY, _upload(_png_bytes())
    )

    assert removed == []
    assert asset_repo.retired == {}
    assert out.url.endswith(uploaded[0])


async def test_failed_write_is_fenced_then_its_file_removed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user_id, kit_id = uuid4(), uuid4()
    uploaded, removed = _patch_storage(monkeypatch)
    asset_repo = _FakeAssetRepo(existing=None, fail_upsert=True)

    with pytest.raises(RuntimeError, match="db upsert failed"):
        await _service(_FakeKitRepo(_kit_row(kit_id, user_id)), asset_repo, user_id).put_logo(
            kit_id, LogoKind.PRIMARY, _upload(_png_bytes())
        )

    assert asset_repo.retired == {uploaded[0]: True}
    assert removed == uploaded


async def test_logo_delete_retry_finishes_cleanup_left_by_a_lost_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user_id, kit_id = uuid4(), uuid4()
    _uploaded, removed = _patch_storage(monkeypatch)
    left_behind = f"{user_id}/brand-kits/{kit_id}/deleted-earlier.png"
    asset_repo = _FakeAssetRepo(existing=None)
    asset_repo.retired = {left_behind: False}

    with pytest.raises(ApiError) as exc:
        await _service(_FakeKitRepo(_kit_row(kit_id, user_id)), asset_repo, user_id).delete_logo(
            kit_id, LogoKind.PRIMARY
        )

    assert exc.value.code == ASSET_NOT_FOUND
    assert removed == [left_behind]
    assert asset_repo.retired == {left_behind: True}
