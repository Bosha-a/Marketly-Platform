"""Latency and query-plan benchmark at 5,000 items (T040, quickstart §4, SC-004)."""

from __future__ import annotations

import math
import time
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import asyncpg
import httpx
import pytest

from app.config import Settings
from app.schemas.common import encode_cursor
from tests.integration.conftest import TestUser
from tests.perf.seed_library import DEFAULT_KIT_ID, seed_bulk_content_items

pytestmark = [pytest.mark.anyio, pytest.mark.perf]

P95_BUDGET_MS = 300.0
SAMPLES = 10


def _p95(samples_ms: list[float]) -> float:
    ordered = sorted(samples_ms)
    idx = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return ordered[idx]


async def _measure_p95(
    api: httpx.AsyncClient,
    token: str,
    params: dict[str, Any] | None = None,
) -> float:
    headers = {"Authorization": f"Bearer {token}"}
    # Warm up one request before sampling.
    warm = await api.get("/api/v1/content", headers=headers, params=params)
    assert warm.status_code == 200

    timings: list[float] = []
    for _ in range(SAMPLES):
        t0 = time.perf_counter()
        resp = await api.get("/api/v1/content", headers=headers, params=params)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert resp.status_code == 200
        timings.append(elapsed_ms)
    return _p95(timings)


async def test_library_list_latency_and_index_plan_at_5000_items(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    db_url = integration_settings.database_url.get_secret_value()
    await seed_bulk_content_items(db_url, user_a.id, 5000)

    # First page
    first_p95 = await _measure_p95(api, user_a.token)
    assert first_p95 < P95_BUDGET_MS, f"First page p95 {first_p95:.1f}ms >= {P95_BUDGET_MS}ms"

    # Deep page (midpoint around item 2500)
    mid_cursor = encode_cursor(
        datetime(2026, 12, 1, 0, 41, 40, tzinfo=UTC),
        UUID("ffffffff-ffff-ffff-ffff-ffffffffffff"),
    )
    deep_p95 = await _measure_p95(api, user_a.token, {"cursor": mid_cursor})
    assert deep_p95 < P95_BUDGET_MS, f"Deep page p95 {deep_p95:.1f}ms >= {P95_BUDGET_MS}ms"

    # Each filter
    filter_cases: list[dict[str, Any]] = [
        {"platform": "instagram"},
        {"favorite": "true"},
        {"brand_kit_id": str(DEFAULT_KIT_ID)},
        {
            "created_from": "2026-12-01T00:10:00Z",
            "created_to": "2026-12-01T00:40:00Z",
        },
        {"q": "50%"},
    ]
    for params in filter_cases:
        p95 = await _measure_p95(api, user_a.token, params)
        assert p95 < P95_BUDGET_MS, f"Filter {params} p95 {p95:.1f}ms >= {P95_BUDGET_MS}ms"

    # Verify Postgres uses content_items_user_created_id_idx for the user's list query.
    conn = await asyncpg.connect(db_url)
    try:
        plan_rows = await conn.fetch(
            """
            explain (analyze, format text)
            select id, platform, caption, image_path, text_model, image_model,
                   is_favorite, created_at, brand_kit_snapshot->>'name'
            from public.content_items
            where user_id = $1
            order by created_at desc, id desc
            limit 21
            """,
            user_a.id,
        )
        plan_text = "\n".join(str(r[0]) for r in plan_rows)
        assert "content_items_user_created_id_idx" in plan_text, plan_text
    finally:
        await conn.close()
