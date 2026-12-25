"""Unit tests for GenerationRepo.start RPC mapping (T006)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.repositories.generations import GenerationRepo, StartResult

pytestmark = pytest.mark.anyio

_USER_ID = UUID("11111111-1111-4111-8111-111111111111")
_GEN_ID = UUID("22222222-2222-4222-8222-222222222222")
_CONTENT_ID = UUID("33333333-3333-4333-8333-333333333333")


@dataclass
class _StubResp:
    data: Any


class _StubQuery:
    def __init__(self, data: Any) -> None:
        self._data = data

    def select(self, *_args: Any, **_kwargs: Any) -> _StubQuery:
        return self

    def eq(self, *_args: Any, **_kwargs: Any) -> _StubQuery:
        return self

    def limit(self, *_args: Any, **_kwargs: Any) -> _StubQuery:
        return self

    def execute(self) -> Any:
        async def _run() -> _StubResp:
            return _StubResp(self._data)

        return _run()


class _StubRpcCall:
    def __init__(self, data: Any) -> None:
        self._data = data

    async def execute(self) -> _StubResp:
        return _StubResp(self._data)


class _StubDb:
    def __init__(self, rpc_data: Any, content_rows: list[dict[str, Any]] | None = None) -> None:
        self.rpc_data = rpc_data
        self.content_rows = content_rows or []
        self.rpc_calls: list[tuple[str, dict[str, Any]]] = []
        self.table_calls: list[str] = []

    def rpc(self, name: str, params: dict[str, Any]) -> _StubRpcCall:
        self.rpc_calls.append((name, params))
        return _StubRpcCall(self.rpc_data)

    def table(self, name: str) -> _StubQuery:
        self.table_calls.append(name)
        return _StubQuery(self.content_rows)


def _gen_row(status: str = "queued") -> dict[str, Any]:
    return {
        "id": str(_GEN_ID),
        "user_id": str(_USER_ID),
        "status": status,
        "stage": None,
        "platform": "instagram",
        "provider": "gemini",
        "text_model": "fake-text-gemini",
        "image_model": "fake-image-gemini",
        "error": None,
        "created_at": "2026-12-14T12:00:00Z",
        "started_at": None,
        "finished_at": None,
    }


async def test_start_created_calls_rpc_and_sets_content_id_none() -> None:
    db = _StubDb({"outcome": "created", "generation": _gen_row("queued")})
    repo = GenerationRepo(db, _USER_ID)  # type: ignore[arg-type]
    row_arg = {"id": str(_GEN_ID), "brief": "Launch espresso blend"}

    res = await repo.start(row_arg, "idem-key-1234", "a" * 64)

    assert db.rpc_calls == [
        (
            "start_generation",
            {
                "p_row": row_arg,
                "p_idempotency_key": "idem-key-1234",
                "p_request_hash": "a" * 64,
                "p_slot_available": True,
            },
        )
    ]
    assert res == StartResult(
        outcome="created",
        row={**_gen_row("queued"), "content_id": None},
        retry_after_s=None,
    )
    assert db.table_calls == []


async def test_start_replayed_resolves_content_id_for_succeeded_row() -> None:
    db = _StubDb(
        {"outcome": "replayed", "generation": _gen_row("succeeded")},
        content_rows=[{"id": str(_CONTENT_ID)}],
    )
    repo = GenerationRepo(db, _USER_ID)  # type: ignore[arg-type]

    res = await repo.start({"id": str(uuid4())}, "idem-key-1234", "b" * 64)

    assert res.outcome == "replayed"
    assert res.retry_after_s is None
    assert res.row is not None
    assert res.row["content_id"] == str(_CONTENT_ID)
    assert db.table_calls == ["content_items"]


async def test_start_key_reused_returns_no_row_or_retry() -> None:
    db = _StubDb({"outcome": "key_reused"})
    repo = GenerationRepo(db, _USER_ID)  # type: ignore[arg-type]

    res = await repo.start({}, "idem-key-1234", "c" * 64)
    assert res == StartResult(outcome="key_reused", row=None, retry_after_s=None)


async def test_start_rate_limited_outcomes_preserve_retry_after() -> None:
    for outcome, delay in (("rate_limited.per_minute", 23), ("rate_limited.concurrent", 10)):
        db = _StubDb({"outcome": outcome, "retry_after_s": delay})
        repo = GenerationRepo(db, _USER_ID)  # type: ignore[arg-type]
        res = await repo.start({}, None, "d" * 64)
        assert res == StartResult(outcome=outcome, row=None, retry_after_s=delay)


async def test_start_passes_regeneration_columns_in_p_row() -> None:
    db = _StubDb({"outcome": "created", "generation": _gen_row("queued")})
    repo = GenerationRepo(db, _USER_ID)  # type: ignore[arg-type]
    src_id = str(uuid4())
    row_arg = {
        "id": str(_GEN_ID),
        "brief": "Regenerated brief",
        "source_content_id": src_id,
        "regenerate_scope": "caption",
    }

    await repo.start(row_arg, None, "e" * 64)

    assert db.rpc_calls == [
        (
            "start_generation",
            {
                "p_row": row_arg,
                "p_idempotency_key": None,
                "p_request_hash": "e" * 64,
                "p_slot_available": True,
            },
        )
    ]


async def test_source_for_returns_item_with_embedded_generation_or_none() -> None:
    source_row = {
        "id": str(_CONTENT_ID),
        "caption": "Original caption",
        "generations": {"brief": "Launch espresso blend", "goal": "promotion"},
    }
    db = _StubDb(rpc_data=None, content_rows=[source_row])
    repo = GenerationRepo(db, _USER_ID)  # type: ignore[arg-type]

    found = await repo.source_for(_CONTENT_ID)
    assert found == source_row
    assert db.table_calls == ["content_items"]

    empty_db = _StubDb(rpc_data=None, content_rows=[])
    empty_repo = GenerationRepo(empty_db, _USER_ID)  # type: ignore[arg-type]
    assert await empty_repo.source_for(_CONTENT_ID) is None
