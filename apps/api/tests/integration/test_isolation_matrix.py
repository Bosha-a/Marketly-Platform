"""OpenAPI-driven cross-tenant isolation matrix (FR-014, QA-R2, ADM-AC1, SC-001)."""

from __future__ import annotations

import httpx
import pytest
from pydantic import SecretStr

from app.config import Settings
from app.main import create_app
from tests.integration.conftest import TestUser
from tests.support.isolation import (
    TestIdentity,
    cleanup_seeded,
    run_matrix,
    seed_all,
    snapshot,
)

pytestmark = [pytest.mark.anyio, pytest.mark.security]


async def test_isolation_matrix_across_all_id_endpoints_fr_014_qa_r2_adm_ac1(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
    user_b: TestUser,
) -> None:
    """FR-014, QA-R2, ADM-AC1, SC-001: Attacker B cannot see or mutate A's seeded data."""
    seeded = await seed_all(user_a.id, SecretStr(user_a.token), integration_settings)
    try:
        before = await snapshot(user_a.id, SecretStr(user_a.token), integration_settings)
        # The snapshot must see A's actual files, or a deleted/overwritten file would
        # go unnoticed by the before/after comparison below.
        assert f'"{seeded["asset_path"]}"' in before
        assert f'"{seeded["image_path"]}"' in before
        app = create_app(integration_settings)

        result = await run_matrix(
            app,
            attacker=TestIdentity(id=user_b.id, token=user_b.token),
            victim_ids=seeded["ids"],
            client=api,
            # Valid request bodies so mutating routes reach the ownership check (404).
            body_overrides={
                "PATCH /api/v1/brand-kits/{brand_kit_id}": {"name": "Matrix Rename"},
                "PATCH /api/v1/content/{content_id}": {"is_favorite": True},
                "POST /api/v1/content/{content_id}/regenerate": {
                    "scope": "caption",
                    "brand_kit_id": seeded["ids"]["brand_kit_id"],
                    "provider": "gemini",
                    "text_model": "fake-text-gemini",
                    "image_model": None,
                    "logo_overlay": None,
                },
            },
        )

        print(
            f"\nIsolation matrix summary: passed={len(result.passed)}, "
            f"not_implemented={len(result.not_implemented)}, failed={len(result.failed)}"
        )
        if result.not_implemented:
            print("Not yet implemented stubs:", ", ".join(result.not_implemented))

        assert result.failed == [], "Isolation matrix failures:\n" + "\n".join(result.failed)

        list_b = await api.get(
            "/api/v1/content",
            headers={"Authorization": f"Bearer {user_b.token}"},
        )
        assert list_b.status_code == 200
        assert list_b.json() == {"items": [], "next_cursor": None}

        after = await snapshot(user_a.id, SecretStr(user_a.token), integration_settings)
        assert after == before
    finally:
        await cleanup_seeded(user_a.id, SecretStr(user_a.token), integration_settings, seeded)
