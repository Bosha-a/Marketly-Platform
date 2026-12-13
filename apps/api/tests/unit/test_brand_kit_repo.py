"""Unit tests for BrandKitRepo PostgREST error mapping and queries (T007)."""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from postgrest.exceptions import APIError as PostgrestAPIError

from app.errors import BRAND_KIT_LIMIT_REACHED, BRAND_KIT_NAME_TAKEN, VALIDATION_FAILED, ApiError
from app.repositories.brand_kits import BrandKitRepo

pytestmark = pytest.mark.anyio


class _FakeBuilder:
    def __init__(
        self,
        *,
        response_data: list[dict[str, Any]] | None = None,
        error: PostgrestAPIError | None = None,
    ) -> None:
        self._response_data = response_data if response_data is not None else []
        self._error = error
        self.calls: list[tuple[str, Any]] = []

    def select(self, *args: Any) -> _FakeBuilder:
        self.calls.append(("select", args))
        return self

    def insert(self, payload: dict[str, Any]) -> _FakeBuilder:
        self.calls.append(("insert", payload))
        return self

    def update(self, payload: dict[str, Any]) -> _FakeBuilder:
        self.calls.append(("update", payload))
        return self

    def delete(self) -> _FakeBuilder:
        self.calls.append(("delete", None))
        return self

    def eq(self, col: str, val: Any) -> _FakeBuilder:
        self.calls.append(("eq", (col, val)))
        return self

    def or_(self, expr: str) -> _FakeBuilder:
        self.calls.append(("or_", expr))
        return self

    def order(self, col: str, *, desc: bool = False) -> _FakeBuilder:
        self.calls.append(("order", (col, desc)))
        return self

    def limit(self, count: int) -> _FakeBuilder:
        self.calls.append(("limit", count))
        return self

    async def execute(self) -> Any:
        if self._error is not None:
            raise self._error
        return SimpleNamespace(data=self._response_data)


class _FakeUserDb:
    def __init__(self, builder: _FakeBuilder) -> None:
        self.builder = builder
        self.last_table: str | None = None

    def table(self, name: str) -> _FakeBuilder:
        self.last_table = name
        return self.builder


_SAMPLE_COLORS = [{"hex": "#112233", "label": None, "role": "primary"}]
_SAMPLE_FONTS = {
    "heading": {"family": "Inter", "fallback": "sans-serif"},
    "body": {"family": "Inter", "fallback": "sans-serif"},
}


async def test_insert_maps_duplicate_name_23505_to_409() -> None:
    err = PostgrestAPIError(
        {
            "code": "23505",
            "message": (
                'duplicate key value violates unique constraint "brand_kits_user_lower_name_idx"'
            ),
            "details": "Key (user_id, lower(name))=(u, acme) already exists.",
        }
    )
    repo = BrandKitRepo(_FakeUserDb(_FakeBuilder(error=err)), uuid4())  # type: ignore[arg-type]

    with pytest.raises(ApiError) as exc_info:
        await repo.insert("Acme", _SAMPLE_COLORS, _SAMPLE_FONTS)

    assert exc_info.value.status == 409
    assert exc_info.value.code == BRAND_KIT_NAME_TAKEN
    assert exc_info.value.details == {
        "fields": {"name": "You already have a Brand Kit with this name."}
    }


async def test_insert_maps_limit_reached_p0001_to_409() -> None:
    err = PostgrestAPIError({"code": "P0001", "message": "brand_kit.limit_reached"})
    repo = BrandKitRepo(_FakeUserDb(_FakeBuilder(error=err)), uuid4())  # type: ignore[arg-type]

    with pytest.raises(ApiError) as exc_info:
        await repo.insert("Kit 21", _SAMPLE_COLORS, _SAMPLE_FONTS)

    assert exc_info.value.status == 409
    assert exc_info.value.code == BRAND_KIT_LIMIT_REACHED
    assert exc_info.value.details == {}


async def test_insert_maps_check_violation_23514_to_422_and_logs_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    err = PostgrestAPIError(
        {
            "code": "23514",
            "message": (
                'new row for relation "brand_kits" violates check constraint '
                '"brand_kits_colors_count"'
            ),
        }
    )
    repo = BrandKitRepo(_FakeUserDb(_FakeBuilder(error=err)), uuid4())  # type: ignore[arg-type]

    with caplog.at_level(logging.WARNING), pytest.raises(ApiError) as exc_info:
        await repo.insert("Bad", _SAMPLE_COLORS, _SAMPLE_FONTS)

    assert exc_info.value.status == 422
    assert exc_info.value.code == VALIDATION_FAILED
    assert any("23514" in rec.message for rec in caplog.records)


async def test_update_maps_duplicate_name_23505_to_409() -> None:
    err = PostgrestAPIError(
        {
            "code": "23505",
            "message": (
                'duplicate key value violates unique constraint "brand_kits_user_lower_name_idx"'
            ),
        }
    )
    repo = BrandKitRepo(_FakeUserDb(_FakeBuilder(error=err)), uuid4())  # type: ignore[arg-type]

    with pytest.raises(ApiError) as exc_info:
        await repo.update(uuid4(), {"name": "Acme"})

    assert exc_info.value.status == 409
    assert exc_info.value.code == BRAND_KIT_NAME_TAKEN
    assert exc_info.value.details == {
        "fields": {"name": "You already have a Brand Kit with this name."}
    }


async def test_unrelated_23505_or_p0001_is_reraised() -> None:
    other_23505 = PostgrestAPIError(
        {
            "code": "23505",
            "message": 'duplicate key value violates unique constraint "some_other_idx"',
        }
    )
    repo_a = BrandKitRepo(_FakeUserDb(_FakeBuilder(error=other_23505)), uuid4())  # type: ignore[arg-type]
    with pytest.raises(PostgrestAPIError):
        await repo_a.insert("Kit", _SAMPLE_COLORS, _SAMPLE_FONTS)

    other_p0001 = PostgrestAPIError({"code": "P0001", "message": "some.other_error"})
    repo_b = BrandKitRepo(_FakeUserDb(_FakeBuilder(error=other_p0001)), uuid4())  # type: ignore[arg-type]
    with pytest.raises(PostgrestAPIError):
        await repo_b.insert("Kit", _SAMPLE_COLORS, _SAMPLE_FONTS)


async def test_insert_sets_authenticated_user_id_and_delete_returns_bool() -> None:
    uid = uuid4()
    builder = _FakeBuilder(response_data=[{"id": str(uuid4()), "user_id": str(uid)}])
    repo = BrandKitRepo(_FakeUserDb(builder), uid)  # type: ignore[arg-type]

    row = await repo.insert("My Kit", _SAMPLE_COLORS, _SAMPLE_FONTS)
    assert row["user_id"] == str(uid)
    insert_call = dict(builder.calls)["insert"]
    assert insert_call["user_id"] == str(uid)

    empty_repo = BrandKitRepo(_FakeUserDb(_FakeBuilder(response_data=[])), uid)  # type: ignore[arg-type]
    assert await empty_repo.delete(uuid4()) is False
    assert await repo.delete(uuid4()) is True


async def test_list_cursor_filter_quotes_reserved_characters() -> None:
    from datetime import UTC, datetime

    builder = _FakeBuilder(response_data=[])
    repo = BrandKitRepo(_FakeUserDb(builder), uuid4())  # type: ignore[arg-type]
    kit_id = uuid4()
    await repo.list(5, (datetime(2026, 12, 13, 8, 0, 0, 123456, tzinfo=UTC), kit_id))

    (expr,) = [arg for name, arg in builder.calls if name == "or_"]
    ts = "2026-12-13T08:00:00.123456Z"
    assert expr == f'created_at.lt."{ts}",and(created_at.eq."{ts}",id.lt."{kit_id}")'
    assert ("limit", 6) in builder.calls


class _FakeBucket:
    def __init__(self, files: list[str]) -> None:
        self.files = list(files)
        self.listed: list[str] = []
        self.removed: list[list[str]] = []

    async def list(self, path: str, options: dict[str, Any]) -> list[dict[str, Any]]:
        self.listed.append(path)
        page = self.files[: options["limit"]]
        return [{"id": "x", "name": name} for name in page] + [{"id": None, "name": "subdir"}]

    async def remove(self, paths: list[str]) -> None:
        self.removed.append(paths)
        names = {p.rsplit("/", 1)[1] for p in paths}
        self.files = [f for f in self.files if f not in names]


async def test_clear_kit_folder_removes_only_files_in_that_kit_folder() -> None:
    from types import SimpleNamespace

    bucket = _FakeBucket([f"{i}.png" for i in range(150)])
    db = SimpleNamespace(storage=SimpleNamespace(from_=lambda name: bucket))
    user_id, kit_id = uuid4(), uuid4()
    await BrandKitRepo(db, user_id).clear_kit_folder(kit_id)  # type: ignore[arg-type]

    folder = f"{user_id}/brand-kits/{kit_id}"
    assert set(bucket.listed) == {folder}
    assert bucket.files == []
    assert all(p.startswith(folder + "/") for batch in bucket.removed for p in batch)
    assert sum(len(batch) for batch in bucket.removed) == 150
