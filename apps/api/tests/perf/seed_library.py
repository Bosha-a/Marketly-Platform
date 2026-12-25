"""Bulk library seeder for latency benchmarks (T040, quickstart §4)."""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import asyncpg
import httpx

from tests.integration.conftest import _load_integration_settings

DEFAULT_KIT_ID = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")


async def seed_bulk_content_items(
    database_url: str,
    user_id: UUID,
    count: int,
    *,
    kit_id: UUID = DEFAULT_KIT_ID,
) -> None:
    """Insert ``count`` realistic ``generations`` and ``content_items`` rows via ``asyncpg``."""
    conn = await asyncpg.connect(database_url)
    try:
        snapshot = json.dumps(
            {
                "id": str(kit_id),
                "name": "Perf Kit",
                "colors": [{"hex": "#112233", "role": "primary"}],
                "fonts": {
                    "heading": {"family": "Inter", "fallback": "sans-serif"},
                    "body": {"family": "Inter", "fallback": "sans-serif"},
                },
                "logo_kinds": [],
            }
        )
        base_ts = datetime(2026, 12, 1, 0, 0, 0, tzinfo=UTC)
        platforms = ("instagram", "facebook", "linkedin")

        gen_rows: list[tuple[Any, ...]] = []
        item_rows: list[tuple[Any, ...]] = []
        for idx in range(count):
            gen_id = uuid4()
            item_id = uuid4()
            platform = platforms[idx % 3]
            created_at = base_ts + timedelta(seconds=idx)
            caption = (
                f"50% off perf post #{idx}" if idx % 20 == 0 else f"Perf benchmark post #{idx}"
            )
            gen_rows.append(
                (
                    gen_id,
                    user_id,
                    None,
                    snapshot,
                    platform,
                    "gemini",
                    "fake-text-gemini",
                    None,
                    "Performance benchmark brief for library query scaling.",
                    "awareness",
                    None,
                    True,
                    "caption",
                    "v1",
                    "succeeded",
                    created_at,
                    created_at,
                )
            )
            item_rows.append(
                (
                    item_id,
                    user_id,
                    gen_id,
                    platform,
                    "gemini",
                    "fake-text-gemini",
                    None,
                    caption,
                    caption,
                    ["perf"],
                    snapshot,
                    idx % 5 == 0,
                    created_at,
                    created_at,
                )
            )

        await conn.executemany(
            """
            insert into public.generations (
              id, user_id, brand_kit_id, brand_kit_snapshot, platform, provider,
              text_model, image_model, brief, goal, call_to_action, include_hashtags,
              output, prompt_version, status, created_at, updated_at
            ) values (
              $1, $2, $3, $4::jsonb, $5, $6,
              $7, $8, $9, $10, $11, $12,
              $13, $14, $15, $16, $17
            )
            """,
            gen_rows,
        )
        await conn.executemany(
            """
            insert into public.content_items (
              id, user_id, generation_id, platform, provider, text_model, image_model,
              caption, original_caption, hashtags, brand_kit_snapshot,
              is_favorite, created_at, updated_at
            ) values (
              $1, $2, $3, $4, $5, $6, $7,
              $8, $9, $10, $11::jsonb,
              $12, $13, $14
            )
            """,
            item_rows,
        )
        await conn.execute("analyze public.content_items")
    finally:
        await conn.close()


async def _ensure_perf_user(user_label: str) -> UUID:
    settings = _load_integration_settings()
    base_url = str(settings.supabase_url).rstrip("/")
    service_key = settings.supabase_service_role_key.get_secret_value()
    email = f"perf-{user_label.lower()}@example.test"
    async with httpx.AsyncClient(
        base_url=base_url,
        headers={
            "apikey": service_key,
            "Authorization": f"Bearer {service_key}",
        },
        timeout=10.0,
    ) as client:
        listed = await client.get("/auth/v1/admin/users")
        listed.raise_for_status()
        for existing in listed.json().get("users", []):
            if existing.get("email") == email:
                return UUID(str(existing["id"]))

        created = await client.post(
            "/auth/v1/admin/users",
            json={
                "email": email,
                "password": "PerfPassword123!",
                "email_confirm": True,
            },
        )
        created.raise_for_status()
        return UUID(str(created.json()["id"]))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user", default="A", help="User label (e.g. A) or UUID.")
    parser.add_argument("--count", type=int, default=5000, help="Number of items to seed.")
    args = parser.parse_args(argv)

    try:
        user_id = UUID(args.user)
    except ValueError:
        user_id = asyncio.run(_ensure_perf_user(args.user))

    settings = _load_integration_settings()
    asyncio.run(
        seed_bulk_content_items(
            settings.database_url.get_secret_value(),
            user_id,
            args.count,
        )
    )
    print(f"Seeded {args.count} content_items for user {user_id}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
