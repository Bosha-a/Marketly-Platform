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
    def __init__(self, response_data: list[dict[str, Any]] | None = None) -> None:
        self._response_data = response_data if response_data is not None else []
        self.calls: list[tuple[str, Any]] = []

    def select(self, *args: Any) -> _FakeAssetBuilder:
        self.calls.append(("select", args))
        return self

    def upsert(self, payload: dict[str, Any], *, on_conflict: str) -> _FakeAssetBuilder:
        self.calls.append(("upsert", (payload, on_conflict)))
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


async def test_upsert_sets_authenticated_user_id_and_conflict_target() -> None:
    uid = uuid4()
    kit_id = uuid4()
    path = f"{uid}/brand-kits/{kit_id}/{uuid4()}.png"
    row = {
        "id": str(uuid4()),
        "user_id": str(uid),
        "brand_kit_id": str(kit_id),
        "kind": "primary",
        "storage_path": path,
        "mime_type": "image/png",
        "width": 512,
        "height": 256,
        "byte_size": 1024,
    }
    builder = _FakeAssetBuilder(response_data=[row])
    repo = BrandAssetRepo(_FakeUserDb(builder), uid)  # type: ignore[arg-type]

    result = await repo.upsert(
        kit_id=kit_id,
        kind=LogoKind.PRIMARY,
        storage_path=path,
        mime_type="image/png",
        width=512,
        height=256,
        byte_size=1024,
    )
    assert result == row
    upsert_payload, conflict = dict(builder.calls)["upsert"]
    assert upsert_payload["user_id"] == str(uid)
    assert upsert_payload["brand_kit_id"] == str(kit_id)
    assert upsert_payload["kind"] == "primary"
    assert conflict == "brand_kit_id,kind"


async def test_get_and_delete_asset() -> None:
    uid = uuid4()
    kit_id = uuid4()
    builder = _FakeAssetBuilder(response_data=[{"id": str(uuid4()), "kind": "icon"}])
    repo = BrandAssetRepo(_FakeUserDb(builder), uid)  # type: ignore[arg-type]

    row = await repo.get(kit_id, LogoKind.ICON)
    assert row is not None
    assert ("eq", ("brand_kit_id", str(kit_id))) in builder.calls
    assert ("eq", ("kind", "icon")) in builder.calls

    assert await repo.delete(kit_id, LogoKind.ICON) is True
    empty_repo = BrandAssetRepo(_FakeUserDb(_FakeAssetBuilder(response_data=[])), uid)  # type: ignore[arg-type]
    assert await empty_repo.delete(kit_id, LogoKind.ICON) is False
