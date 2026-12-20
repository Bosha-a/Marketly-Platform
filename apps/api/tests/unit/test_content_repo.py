"""Unit tests for ContentRepo keyset pagination and user-scoped queries (T007)."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from app.repositories.content import ContentRepo
from app.schemas.content import ContentFilters

pytestmark = pytest.mark.anyio


class _FakeBuilder:
    def __init__(self, response_data: list[dict[str, Any]] | None = None) -> None:
        self._response_data = response_data if response_data is not None else []
        self.calls: list[tuple[str, Any]] = []

    def select(self, *args: Any) -> _FakeBuilder:
        self.calls.append(("select", args))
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

    def gte(self, col: str, val: Any) -> _FakeBuilder:
        self.calls.append(("gte", (col, val)))
        return self

    def lt(self, col: str, val: Any) -> _FakeBuilder:
        self.calls.append(("lt", (col, val)))
        return self

    def is_(self, col: str, val: Any) -> _FakeBuilder:
        self.calls.append(("is_", (col, val)))
        return self

    def in_(self, col: str, val: Any) -> _FakeBuilder:
        self.calls.append(("in_", (col, val)))
        return self

    def filter(self, col: str, op: str, val: Any) -> _FakeBuilder:
        self.calls.append(("filter", (col, op, val)))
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
        return SimpleNamespace(data=self._response_data)


class _FakeUserDb:
    def __init__(self, builder: _FakeBuilder) -> None:
        self.builder = builder
        self.tables: list[str] = []

    def table(self, name: str) -> _FakeBuilder:
        self.tables.append(name)
        return self.builder


async def test_list_keyset_filter_and_limit_plus_one() -> None:
    builder = _FakeBuilder(response_data=[])
    db = _FakeUserDb(builder)
    repo = ContentRepo(db, uuid4())  # type: ignore[arg-type]
    item_id = uuid4()
    ts = datetime(2026, 12, 15, 10, 30, 0, 654321, tzinfo=UTC)

    await repo.list(ContentFilters(), 20, after=(ts, item_id))

    assert db.tables == ["content_items"]
    (expr,) = [arg for name, arg in builder.calls if name == "or_"]
    ts_str = "2026-12-15T10:30:00.654321Z"
    assert expr == f'created_at.lt."{ts_str}",and(created_at.eq."{ts_str}",id.lt."{item_id}")'
    assert ("order", ("created_at", True)) in builder.calls
    assert ("order", ("id", True)) in builder.calls
    assert ("limit", 21) in builder.calls


async def test_repo_methods_stay_on_user_db() -> None:
    builder = _FakeBuilder(response_data=[])
    db = _FakeUserDb(builder)
    repo = ContentRepo(db, uuid4())  # type: ignore[arg-type]
    item_id = uuid4()

    await repo.get(item_id)
    await repo.list(ContentFilters(), 10)
    await repo.update(item_id, {"is_favorite": True})
    await repo.revert_caption(item_id)
    await repo.delete(item_id)
    await repo.pending_cleanup(limit=20)
    await repo.mark_removed(["u/g/c.png"])
    await repo.versions(item_id)

    assert db.tables == [
        "content_items",
        "content_items",
        "content_items",
        "content_items",
        "content_items",
        "generated_image_cleanup",
        "generated_image_cleanup",
        "content_items",
    ]


async def test_versions_orders_oldest_first_by_created_at_and_id() -> None:
    group_id = uuid4()
    builder = _FakeBuilder(response_data=[])
    db = _FakeUserDb(builder)
    repo = ContentRepo(db, uuid4())  # type: ignore[arg-type]

    await repo.versions(group_id)

    assert db.tables == ["content_items"]
    assert ("select", ("id, created_at, source_content_id",)) in builder.calls
    assert ("eq", ("version_group_id", str(group_id))) in builder.calls
    assert ("order", ("created_at", False)) in builder.calls
    assert ("order", ("id", False)) in builder.calls
