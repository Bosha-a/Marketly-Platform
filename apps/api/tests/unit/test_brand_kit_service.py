"""Unit tests for BrandKitService delete ordering and list containment."""

from __future__ import annotations

from typing import Any, cast
from uuid import UUID, uuid4

import pytest

from app.errors import ApiError
from app.repositories.brand_kits import BrandKitRepo
from app.schemas.common import PageParams
from app.services.brand_kits import BrandKitService

pytestmark = pytest.mark.anyio

_FONTS = {
    "heading": {"family": "Inter", "fallback": "sans-serif"},
    "body": {"family": "Inter", "fallback": "sans-serif"},
}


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
        self,
        *,
        rows: list[dict[str, Any]] | None = None,
        storage_error: bool = False,
        fail_sweep: int | None = None,
    ):
        self.rows = rows or []
        self.storage_error = storage_error
        self.fail_sweep = fail_sweep
        self.sweeps = 0
        self.calls: list[str] = []
        self.deleted = False

    async def list(self, limit: int, after: Any = None) -> list[dict[str, Any]]:
        return self.rows[: limit + 1]

    async def get(self, kit_id: UUID) -> dict[str, Any] | None:
        self.calls.append("get")
        return None if self.deleted or not self.rows else self.rows[0]

    async def clear_kit_folder(self, kit_id: UUID) -> None:
        self.calls.append("clear_kit_folder")
        self.sweeps += 1
        if self.storage_error and (self.fail_sweep is None or self.sweeps == self.fail_sweep):
            raise RuntimeError("storage unavailable")

    async def delete(self, kit_id: UUID) -> bool:
        self.calls.append("delete")
        self.deleted = True
        return True


def _service(repo: _FakeRepo) -> BrandKitService:
    return BrandKitService(cast(BrandKitRepo, repo))


async def test_delete_clears_the_folder_before_and_after_the_row() -> None:
    repo = _FakeRepo(rows=[_row("2026-12-13T08:00:00+00:00")])
    await _service(repo).delete(uuid4())
    assert repo.calls == ["get", "clear_kit_folder", "delete", "clear_kit_folder"]


async def test_storage_failure_before_the_row_keeps_the_kit() -> None:
    repo = _FakeRepo(rows=[_row("2026-12-13T08:00:00+00:00")], storage_error=True, fail_sweep=1)
    with pytest.raises(RuntimeError):
        await _service(repo).delete(uuid4())
    assert "delete" not in repo.calls
    assert repo.deleted is False


async def test_storage_failure_after_the_row_still_reports_success() -> None:
    repo = _FakeRepo(rows=[_row("2026-12-13T08:00:00+00:00")], storage_error=True, fail_sweep=2)
    await _service(repo).delete(uuid4())  # no exception: the kit is gone
    assert repo.deleted is True


async def test_delete_of_missing_kit_sweeps_own_folder_then_404s() -> None:
    repo = _FakeRepo(rows=[])
    with pytest.raises(ApiError) as exc_info:
        await _service(repo).delete(uuid4())
    assert exc_info.value.status == 404
    assert exc_info.value.code == "brand_kit.not_found"
    assert repo.calls == ["get", "clear_kit_folder"]


async def test_missing_kit_is_still_404_when_storage_is_down() -> None:
    repo = _FakeRepo(rows=[], storage_error=True)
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
