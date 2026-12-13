"""Unit tests for BrandAssetRepo over UserDb (T011)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from app.repositories.brand_assets import BrandAssetRepo
from app.schemas.brand_kits import LogoKind

pytestmark = pytest.mark.anyio


class _FakeAssetBuilder:
    def __init__(
        self,
        response_data: list[dict[str, Any]] | None = None,
        *,
        error: Exception | None = None,
    ) -> None:
        self._response_data = response_data if response_data is not None else []
        self._error = error
        self.calls: list[tuple[str, Any]] = []

    def select(self, *args: Any) -> _FakeAssetBuilder:
        self.calls.append(("select", args))
        return self

    def insert(self, payload: dict[str, Any]) -> _FakeAssetBuilder:
        self.calls.append(("insert", payload))
        return self

    def update(self, payload: dict[str, Any]) -> _FakeAssetBuilder:
        self.calls.append(("update", payload))
        return self

    def delete(self) -> _FakeAssetBuilder:
        self.calls.append(("delete", None))
        return self

    def eq(self, col: str, val: Any) -> _FakeAssetBuilder:
        self.calls.append(("eq", (col, val)))
        return self

    def in_(self, col: str, vals: list[str]) -> _FakeAssetBuilder:
        self.calls.append(("in_", (col, vals)))
        return self

    async def execute(self) -> Any:
        if self._error is not None:
            raise self._error
        return SimpleNamespace(data=self._response_data)


class _FakeUserDb:
    def __init__(self, builder: _FakeAssetBuilder) -> None:
        self.builder = builder

    def table(self, name: str) -> _FakeAssetBuilder:
        assert name == "brand_assets"
        return self.builder


async def test_list_for_kits_empty_returns_empty_without_query() -> None:
    builder = _FakeAssetBuilder()
    repo = BrandAssetRepo(_FakeUserDb(builder), uuid4())  # type: ignore[arg-type]
    assert await repo.list_for_kits([]) == []
    assert builder.calls == []


_FIELDS: dict[str, Any] = {
    "kind": LogoKind.PRIMARY,
    "mime_type": "image/png",
    "width": 512,
    "height": 256,
    "byte_size": 1024,
}


async def test_insert_sets_authenticated_user_id() -> None:
    uid, kit_id = uuid4(), uuid4()
    path = f"{uid}/brand-kits/{kit_id}/{uuid4()}.png"
    builder = _FakeAssetBuilder(response_data=[{"id": "x"}])
    repo = BrandAssetRepo(_FakeUserDb(builder), uid)  # type: ignore[arg-type]

    assert await repo.insert(kit_id=kit_id, storage_path=path, **_FIELDS) is True
    payload = dict(builder.calls)["insert"]
    assert payload["user_id"] == str(uid)
    assert payload["brand_kit_id"] == str(kit_id)
    assert payload["kind"] == "primary"
    assert payload["storage_path"] == path


async def test_insert_reports_a_taken_slot_and_raises_other_errors() -> None:
    from postgrest.exceptions import APIError

    uid, kit_id = uuid4(), uuid4()
    taken = APIError({"code": "23505", "message": "duplicate key"})
    repo = BrandAssetRepo(_FakeUserDb(_FakeAssetBuilder(error=taken)), uid)  # type: ignore[arg-type]
    assert await repo.insert(kit_id=kit_id, storage_path="p", **_FIELDS) is False

    fk = APIError({"code": "23503", "message": "fk"})
    repo = BrandAssetRepo(_FakeUserDb(_FakeAssetBuilder(error=fk)), uid)  # type: ignore[arg-type]
    with pytest.raises(APIError):
        await repo.insert(kit_id=kit_id, storage_path="p", **_FIELDS)


async def test_replace_is_a_compare_and_swap_on_the_expected_path() -> None:
    uid, kit_id = uuid4(), uuid4()
    builder = _FakeAssetBuilder(response_data=[{"id": "x"}])
    repo = BrandAssetRepo(_FakeUserDb(builder), uid)  # type: ignore[arg-type]

    swapped = await repo.replace(
        kit_id=kit_id, expected_path="old.png", storage_path="new.png", **_FIELDS
    )
    assert swapped is True
    assert ("eq", ("storage_path", "old.png")) in builder.calls
    assert ("eq", ("brand_kit_id", str(kit_id))) in builder.calls

    lost = BrandAssetRepo(_FakeUserDb(_FakeAssetBuilder(response_data=[])), uid)  # type: ignore[arg-type]
    assert (
        await lost.replace(kit_id=kit_id, expected_path="old.png", storage_path="n", **_FIELDS)
        is False
    )


async def test_get_and_delete_asset() -> None:
    uid = uuid4()
    kit_id = uuid4()
    builder = _FakeAssetBuilder(
        response_data=[{"id": str(uuid4()), "kind": "icon", "storage_path": "deleted.png"}]
    )
    repo = BrandAssetRepo(_FakeUserDb(builder), uid)  # type: ignore[arg-type]

    row = await repo.get(kit_id, LogoKind.ICON)
    assert row is not None
    assert ("eq", ("brand_kit_id", str(kit_id))) in builder.calls
    assert ("eq", ("kind", "icon")) in builder.calls

    assert await repo.delete(kit_id, LogoKind.ICON) == "deleted.png"
    empty_repo = BrandAssetRepo(_FakeUserDb(_FakeAssetBuilder(response_data=[])), uid)  # type: ignore[arg-type]
    assert await empty_repo.delete(kit_id, LogoKind.ICON) is None


class _FakeTableDb:
    def __init__(self, builder: _FakeAssetBuilder) -> None:
        self.builder = builder
        self.tables: list[str] = []

    def table(self, name: str) -> _FakeAssetBuilder:
        self.tables.append(name)
        return self.builder


async def test_fence_reports_queued_committed_and_already_queued() -> None:
    from postgrest.exceptions import APIError

    uid, kit_id = uuid4(), uuid4()
    path = f"{uid}/brand-kits/{kit_id}/a.png"

    queued = _FakeAssetBuilder(response_data=[{"storage_path": path}])
    db = _FakeTableDb(queued)
    assert await BrandAssetRepo(db, uid).retire_unused_path(kit_id, path) is True  # type: ignore[arg-type]
    assert db.tables == ["brand_asset_cleanup"]
    assert dict(queued.calls)["insert"] == {
        "storage_path": path,
        "user_id": str(uid),
        "brand_kit_id": str(kit_id),
    }

    # The queue's trigger drops the insert when a row names the path: the write committed.
    named = _FakeTableDb(_FakeAssetBuilder(response_data=[]))
    assert await BrandAssetRepo(named, uid).retire_unused_path(kit_id, path) is False  # type: ignore[arg-type]

    dup = APIError({"code": "23505", "message": "duplicate key"})
    again = _FakeTableDb(_FakeAssetBuilder(error=dup))
    assert await BrandAssetRepo(again, uid).retire_unused_path(kit_id, path) is True  # type: ignore[arg-type]
