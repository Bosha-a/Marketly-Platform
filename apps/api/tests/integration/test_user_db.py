"""Integration tests proving UserDb runs under caller RLS (US2-AC1, AU-R12)."""

from __future__ import annotations

import contextlib
from uuid import uuid4

import pytest
from postgrest.exceptions import APIError as PostgrestAPIError
from pydantic import SecretStr
from storage3.exceptions import StorageApiError

from app.config import Settings
from app.db.user_db import user_db_for
from tests.integration.conftest import TestUser

pytestmark = pytest.mark.anyio

_VALID_FONTS = {
    "heading": {"family": "Inter", "fallback": "sans-serif"},
    "body": {"family": "Inter", "fallback": "sans-serif"},
}
_VALID_COLORS = [{"hex": "#112233", "role": "primary"}]
_PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\rIDATx\x9cc`\x00\x00\x00"
    b"\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
)


async def test_user_db_enforces_rls_without_service_filters_us2_ac1_au_r12(
    integration_settings: Settings,
    user_a: TestUser,
    user_b: TestUser,
) -> None:
    """US2-AC1, AU-R12: UserDb sees only caller rows and fails cross-tenant writes/storage."""
    db_a = user_db_for(user_a.id, SecretStr(user_a.token), integration_settings)
    db_b = user_db_for(user_b.id, SecretStr(user_b.token), integration_settings)

    uploaded_path = f"{user_a.id}/{uuid4()}/{uuid4()}.png"

    try:
        ins_a = await (
            db_a.table("brand_kits")
            .insert(
                {
                    "user_id": str(user_a.id),
                    "name": f"Kit A {uuid4().hex[:6]}",
                    "colors": _VALID_COLORS,
                    "fonts": _VALID_FONTS,
                }
            )
            .execute()
        )
        ins_b = await (
            db_b.table("brand_kits")
            .insert(
                {
                    "user_id": str(user_b.id),
                    "name": f"Kit B {uuid4().hex[:6]}",
                    "colors": _VALID_COLORS,
                    "fonts": _VALID_FONTS,
                }
            )
            .execute()
        )
        kit_a_id = ins_a.data[0]["id"]
        kit_b_id = ins_b.data[0]["id"]

        # Select without eq("user_id", ...) returns only A's row.
        a_rows = await db_a.table("brand_kits").select("id, user_id").execute()
        assert [row["id"] for row in a_rows.data] == [kit_a_id]

        # Updating B's row as A affects 0 rows.
        upd = (
            await db_a.table("brand_kits").update({"name": "Hijacked"}).eq("id", kit_b_id).execute()
        )
        assert upd.data == []

        # Inserting a row claiming user_id = B as A raises PostgREST 42501.
        with pytest.raises(PostgrestAPIError) as exc_info:
            await (
                db_a.table("brand_kits")
                .insert(
                    {
                        "user_id": str(user_b.id),
                        "name": "Spoofed",
                        "colors": _VALID_COLORS,
                        "fonts": _VALID_FONTS,
                    }
                )
                .execute()
            )
        assert exc_info.value.code == "42501"

        # Uploads need a running generation (abuse_limits), even under A's own prefix.
        with pytest.raises(StorageApiError):
            await db_a.storage.from_("generated-images").upload(
                uploaded_path,
                _PNG_1X1,
                {"content-type": "image/png"},
            )
        with pytest.raises(StorageApiError):
            await db_a.storage.from_("generated-images").upload(
                f"{user_b.id}/{uuid4()}/evil.png",
                _PNG_1X1,
                {"content-type": "image/png"},
            )
    finally:
        with contextlib.suppress(Exception):
            await db_a.storage.from_("generated-images").remove([uploaded_path])
        await db_a.aclose()
        await db_b.aclose()
