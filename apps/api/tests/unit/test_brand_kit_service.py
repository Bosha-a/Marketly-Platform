"""Unit tests for BrandKitService delete ordering and list containment."""

from __future__ import annotations

from typing import Any, cast
from uuid import UUID, uuid4

import pytest

from app.config import Settings
from app.errors import ApiError
from app.repositories.brand_kits import BrandKitRepo
from app.schemas.common import PageParams
from app.services.brand_kits import BrandKitService
from app.storage import signing

pytestmark = pytest.mark.anyio

_FONTS = {
    "heading": {"family": "Inter", "fallback": "sans-serif"},
    "body": {"family": "Inter", "fallback": "sans-serif"},
}


def _make_settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="development",
        supabase_url="http://127.0.0.1:54321",  # type: ignore[arg-type]
        supabase_anon_key="anon-key",  # type: ignore[arg-type]
        supabase_service_role_key="service-role-key",  # type: ignore[arg-type]
        database_url="postgresql://postgres:postgres@127.0.0.1:54322/postgres",  # type: ignore[arg-type]
        cors_origins=["http://localhost:3000"],
        git_sha="bk-service-test",
    )


def _row(created: str, *, colors: Any = None) -> dict[str, Any]:
    return {
        "id": str(uuid4()),
        "user_id": str(uuid4()),
        "name": f"Kit {created}",
        "colors": colors if colors is not None else [{"hex": "#112233", "role": "primary"}],
        "fonts": _FONTS,
        "created_at": created,
        "updated_at": created,
    }


class _FakeRepo:
    def __init__(
        self, *, rows: list[dict[str, Any]] | None = None, tombstoned: bool = False
    ) -> None:
        self.rows = rows or []
        self.calls: list[str] = []
        self.deleted = False
        self.tombstoned = tombstoned

    async def was_deleted(self, kit_id: UUID) -> bool:
        self.calls.append("was_deleted")
        return self.tombstoned or self.deleted

    async def list(self, limit: int, after: Any = None) -> list[dict[str, Any]]:
        return self.rows[: limit + 1]

    async def get(self, kit_id: UUID) -> dict[str, Any] | None:
        self.calls.append("get")
        return None if self.deleted or not self.rows else self.rows[0]

    async def delete(self, kit_id: UUID) -> bool:
        self.calls.append("delete")
        self.deleted = True
        return True


def _patch_clear_folder(
    monkeypatch: pytest.MonkeyPatch,
    repo: _FakeRepo,
    *,
    storage_error: bool = False,
    fail_sweep: int | None = None,
) -> None:
    sweeps = 0

    async def _fake_clear_folder(_settings: Settings, _bucket: str, _folder: str) -> None:
        nonlocal sweeps
        repo.calls.append("clear_folder")
        sweeps += 1
        if storage_error and (fail_sweep is None or sweeps == fail_sweep):
            raise RuntimeError("storage unavailable")

    monkeypatch.setattr(signing, "clear_folder", _fake_clear_folder)


def _service(repo: _FakeRepo) -> BrandKitService:
    return BrandKitService(
        cast(BrandKitRepo, repo),
        settings=_make_settings(),
        user_id=uuid4(),
    )


async def test_delete_clears_the_folder_before_and_after_the_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _FakeRepo(rows=[_row("2026-12-13T08:00:00+00:00")])
    _patch_clear_folder(monkeypatch, repo)
    await _service(repo).delete(uuid4())
    assert repo.calls == ["get", "clear_folder", "delete", "clear_folder"]


async def test_storage_failure_before_the_row_keeps_the_kit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _FakeRepo(rows=[_row("2026-12-13T08:00:00+00:00")])
    _patch_clear_folder(monkeypatch, repo, storage_error=True, fail_sweep=1)
    with pytest.raises(RuntimeError):
        await _service(repo).delete(uuid4())
    assert "delete" not in repo.calls
    assert repo.deleted is False


async def test_storage_failure_after_the_row_still_reports_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _FakeRepo(rows=[_row("2026-12-13T08:00:00+00:00")])
    _patch_clear_folder(monkeypatch, repo, storage_error=True, fail_sweep=2)
    await _service(repo).delete(uuid4())  # no exception: the kit is gone
    assert repo.deleted is True


async def test_delete_of_a_kit_the_caller_deleted_sweeps_again_then_404s(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A retry after a lost response or failed second sweep finishes the cleanup."""
    repo = _FakeRepo(rows=[], tombstoned=True)
    _patch_clear_folder(monkeypatch, repo)
    with pytest.raises(ApiError) as exc_info:
        await _service(repo).delete(uuid4())
    assert exc_info.value.status == 404
    assert exc_info.value.code == "brand_kit.not_found"
    assert repo.calls == ["get", "was_deleted", "clear_folder"]


async def test_delete_of_an_id_that_never_existed_touches_no_storage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No tombstone, no evidence the caller ever owned the kit: nothing is swept."""
    repo = _FakeRepo(rows=[])
    _patch_clear_folder(monkeypatch, repo)
    with pytest.raises(ApiError) as exc_info:
        await _service(repo).delete(uuid4())
    assert exc_info.value.status == 404
    assert repo.calls == ["get", "was_deleted"]


async def test_deleted_kit_is_still_404_when_storage_is_down(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _FakeRepo(rows=[], tombstoned=True)
    _patch_clear_folder(monkeypatch, repo, storage_error=True)
    with pytest.raises(ApiError) as exc_info:
        await _service(repo).delete(uuid4())
    assert exc_info.value.status == 404


async def test_list_skips_an_unreadable_row_and_keeps_paginating() -> None:
    good_new = _row("2026-12-13T08:00:03+00:00")
    legacy_bad = _row("2026-12-13T08:00:02+00:00", colors=[{"hex": "nope", "role": "x"}])
    extra = _row("2026-12-13T08:00:01+00:00")
    repo = _FakeRepo(rows=[good_new, legacy_bad, extra])

    page = await _service(repo).list(PageParams(limit=2))

    assert [str(item.id) for item in page.items] == [good_new["id"]]
    # The cursor points past the skipped row, so the next page starts at `extra`.
    assert page.next_cursor is not None
    next_params = PageParams(limit=2, cursor=page.next_cursor)
    assert next_params.decoded_cursor is not None
    assert str(next_params.decoded_cursor[1]) == legacy_bad["id"]
