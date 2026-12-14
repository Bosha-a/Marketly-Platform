"""Integration tests for generation safeguards: idempotency, limits, sweeper, session (012)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import httpx
import jwt
import pytest
from httpx import ASGITransport
from pydantic import SecretStr

from app.config import Settings
from app.db.user_db import user_db_for
from app.generation.idempotency import GENERATION_CREATE_SCOPE, request_hash_for
from app.main import create_app
from app.schemas.generations import GenerationCreate
from tests.integration.conftest import TestUser
from tests.support.generations import RecorderState, install_recording_adapter, wait_terminal

pytestmark = pytest.mark.anyio


def _auth(token: str, idem_key: str | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {token}"}
    if idem_key is not None:
        headers["Idempotency-Key"] = idem_key
    return headers


async def _create_kit(client: httpx.AsyncClient, user: TestUser) -> str:
    res = await client.post(
        "/api/v1/brand-kits",
        headers=_auth(user.token),
        json={
            "name": f"Safeguards Kit {uuid4().hex[:6]}",
            "colors": [{"hex": "#112233", "role": "primary"}],
            "fonts": {
                "heading": {"family": "Inter", "fallback": "sans-serif"},
                "body": {"family": "Inter", "fallback": "sans-serif"},
            },
        },
    )
    assert res.status_code == 201
    return str(res.json()["id"])


async def _save_key(
    client: httpx.AsyncClient,
    user: TestUser,
    provider: str = "gemini",
    prefix: str = "fake-ok",
) -> None:
    res = await client.put(
        f"/api/v1/credentials/{provider}",
        headers=_auth(user.token),
        json={"api_key": f"{prefix}-{uuid4().hex}"},
    )
    assert res.status_code == 200


def _gen_body(kit_id: str, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "brand_kit_id": kit_id,
        "platform": "instagram",
        "provider": "gemini",
        "text_model": "fake-text-gemini",
        "image_model": "fake-image-gemini",
        "brief": "Safeguards espresso launch campaign brief.",
        "goal": "promotion",
        "call_to_action": None,
        "include_hashtags": True,
        "output": "caption_and_image",
        "logo_overlay": None,
    }
    body.update(overrides)
    return body


async def test_idempotent_replay_headers_single_row_and_single_provider_call(
    integration_settings: Settings,
    user_a: TestUser,
) -> None:
    app = create_app(integration_settings)
    recorder = install_recording_adapter(app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        kit_id = await _create_kit(client, user_a)
        await _save_key(client, user_a, "gemini", "fake-ok")
        recorder.calls.clear()

        key = f"idem-dup-{uuid4().hex[:12]}"
        body = _gen_body(kit_id)

        r1 = await client.post("/api/v1/generations", headers=_auth(user_a.token, key), json=body)
        assert r1.status_code == 202
        assert "Idempotent-Replayed" not in r1.headers
        gen_id = r1.json()["id"]

        await wait_terminal(client, user_a.token, gen_id)

        r2 = await client.post("/api/v1/generations", headers=_auth(user_a.token, key), json=body)
        assert r2.status_code == 202
        assert r2.headers.get("Idempotent-Replayed") == "true"
        assert r2.headers["Location"] == f"/api/v1/generations/{gen_id}"
        assert r2.json()["id"] == gen_id
        assert [c.method for c in recorder.calls] == ["generate_caption", "generate_image"]

        db = user_db_for(user_a.id, SecretStr(user_a.token), integration_settings)
        try:
            rows = (
                await db.table("generations").select("id").eq("idempotency_key", key).execute()
            ).data
            assert len(rows) == 1
        finally:
            await db.aclose()


async def test_concurrent_same_key_creates_one_row_and_matching_ids(
    integration_settings: Settings,
    user_a: TestUser,
) -> None:
    app = create_app(integration_settings)
    recorder = install_recording_adapter(app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        kit_id = await _create_kit(client, user_a)
        await _save_key(client, user_a, "gemini", "fake-ok")
        recorder.calls.clear()

        key = f"idem-conc-{uuid4().hex[:12]}"
        body = _gen_body(kit_id)

        # Three, the per-user slot count: each in-flight request holds a slot until the
        # database answers, so more than three at once may get a retryable 429 instead.
        responses = await asyncio.gather(
            *[
                client.post("/api/v1/generations", headers=_auth(user_a.token, key), json=body)
                for _ in range(3)
            ]
        )
        assert all(r.status_code == 202 for r in responses)
        ids = {r.json()["id"] for r in responses}
        assert len(ids) == 1
        gen_id = next(iter(ids))
        await wait_terminal(client, user_a.token, gen_id)

        assert [c.method for c in recorder.calls] == ["generate_caption", "generate_image"]


async def test_same_key_different_brief_returns_409_and_keeps_one_row(
    api: httpx.AsyncClient,
    integration_settings: Settings,
    user_a: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)
    await _save_key(api, user_a, "gemini", "fake-ok")
    key = f"idem-reuse-{uuid4().hex[:12]}"

    r1 = await api.post(
        "/api/v1/generations",
        headers=_auth(user_a.token, key),
        json=_gen_body(kit_id, brief="First brief with enough length to pass."),
    )
    assert r1.status_code == 202
    await wait_terminal(api, user_a.token, r1.json()["id"])

    r2 = await api.post(
        "/api/v1/generations",
        headers=_auth(user_a.token, key),
        json=_gen_body(kit_id, brief="Different brief with the exact same key."),
    )
    assert r2.status_code == 409
    assert r2.json()["error"]["code"] == "idempotency.key_reused"

    db = user_db_for(user_a.id, SecretStr(user_a.token), integration_settings)
    try:
        rows = (
            await db.table("generations").select("id").eq("idempotency_key", key).execute()
        ).data
        assert len(rows) == 1
    finally:
        await db.aclose()


async def test_replay_succeeds_after_brand_kit_deleted(
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)
    await _save_key(api, user_a, "gemini", "fake-ok")
    key = f"idem-delkit-{uuid4().hex[:12]}"
    body = _gen_body(kit_id)

    r1 = await api.post("/api/v1/generations", headers=_auth(user_a.token, key), json=body)
    assert r1.status_code == 202
    gen_id = r1.json()["id"]
    await wait_terminal(api, user_a.token, gen_id)

    del_res = await api.delete(f"/api/v1/brand-kits/{kit_id}", headers=_auth(user_a.token))
    assert del_res.status_code == 204

    r2 = await api.post("/api/v1/generations", headers=_auth(user_a.token, key), json=body)
    assert r2.status_code == 202
    assert r2.json()["id"] == gen_id
    assert r2.headers.get("Idempotent-Replayed") == "true"


async def test_post_without_key_creates_distinct_rows(
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_id = await _create_kit(api, user_a)
    await _save_key(api, user_a, "gemini", "fake-ok")
    body = _gen_body(kit_id)

    r1 = await api.post("/api/v1/generations", headers=_auth(user_a.token), json=body)
    r2 = await api.post("/api/v1/generations", headers=_auth(user_a.token), json=body)
    assert r1.status_code == 202
    assert r2.status_code == 202
    assert r1.json()["id"] != r2.json()["id"]
    await wait_terminal(api, user_a.token, r1.json()["id"])
    await wait_terminal(api, user_a.token, r2.json()["id"])


async def test_per_minute_limit_11th_returns_429_and_replay_still_202(
    api: httpx.AsyncClient,
    user_a: TestUser,
    user_b: TestUser,
) -> None:
    kit_a = await _create_kit(api, user_a)
    kit_b = await _create_kit(api, user_b)
    await _save_key(api, user_a, "gemini", "fake-ok")
    await _save_key(api, user_b, "gemini", "fake-ok")

    first_key = f"idem-lim-first-{uuid4().hex[:8]}"
    first_body = _gen_body(kit_a, output="caption", image_model=None)
    first_res = await api.post(
        "/api/v1/generations",
        headers=_auth(user_a.token, first_key),
        json=first_body,
    )
    assert first_res.status_code == 202
    await wait_terminal(api, user_a.token, first_res.json()["id"])

    for i in range(9):
        res = await api.post(
            "/api/v1/generations",
            headers=_auth(user_a.token),
            json=_gen_body(
                kit_a,
                output="caption",
                image_model=None,
                brief=f"Limit test brief #{i} enough chars.",
            ),
        )
        assert res.status_code == 202
        await wait_terminal(api, user_a.token, res.json()["id"])

    eleventh = await api.post(
        "/api/v1/generations",
        headers=_auth(user_a.token),
        json=_gen_body(kit_a, output="caption", image_model=None),
    )
    assert eleventh.status_code == 429
    err = eleventh.json()["error"]
    assert err["code"] == "rate_limited.per_minute"
    retry_after = int(eleventh.headers["Retry-After"])
    assert 1 <= retry_after <= 60
    assert err["details"] == {"retry_after_s": retry_after}

    # User A at the limit: replay still returns 202
    replay = await api.post(
        "/api/v1/generations",
        headers=_auth(user_a.token, first_key),
        json=first_body,
    )
    assert replay.status_code == 202
    assert replay.json()["id"] == first_res.json()["id"]
    assert replay.headers.get("Idempotent-Replayed") == "true"

    # User A at the limit: User B is unaffected
    user_b_res = await api.post(
        "/api/v1/generations",
        headers=_auth(user_b.token),
        json=_gen_body(kit_b, output="caption", image_model=None),
    )
    assert user_b_res.status_code == 202
    await wait_terminal(api, user_b.token, user_b_res.json()["id"])


async def test_concurrent_limit_4th_while_3_slow_jobs_running_returns_429(
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_a = await _create_kit(api, user_a)
    await _save_key(api, user_a, "gemini", "fake-slow")

    active_ids: list[str] = []
    try:
        for i in range(3):
            res = await api.post(
                "/api/v1/generations",
                headers=_auth(user_a.token),
                json=_gen_body(kit_a, brief=f"Slow concurrent job #{i} with enough text."),
            )
            assert res.status_code == 202
            active_ids.append(res.json()["id"])

        fourth = await api.post(
            "/api/v1/generations",
            headers=_auth(user_a.token),
            json=_gen_body(kit_a, brief="Fourth concurrent job should be refused."),
        )
        assert fourth.status_code == 429
        assert fourth.headers["Retry-After"] == "10"
        assert fourth.json()["error"]["code"] == "rate_limited.concurrent"
        assert fourth.json()["error"]["details"] == {"retry_after_s": 10}
    finally:
        for gid in active_ids:
            await api.post(f"/api/v1/generations/{gid}/cancel", headers=_auth(user_a.token))


async def test_owner_marking_rows_finished_cannot_free_concurrent_slots(
    integration_settings: Settings,
    user_a: TestUser,
) -> None:
    """Owners may write their own rows' status; the 4th start stays refused while jobs run."""
    entered = 0
    all_entered = asyncio.Event()
    release = asyncio.Event()

    async def _hold_caption(_req: Any) -> None:
        nonlocal entered
        entered += 1
        if entered == 3:
            all_entered.set()
        await release.wait()

    app = create_app(integration_settings)
    install_recording_adapter(app, state=RecorderState(on_caption=_hold_caption))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        try:
            kit_a = await _create_kit(client, user_a)
            await _save_key(client, user_a, "gemini", "fake-ok")

            active_ids: list[str] = []
            for i in range(3):
                res = await client.post(
                    "/api/v1/generations",
                    headers=_auth(user_a.token),
                    json=_gen_body(kit_a, brief=f"Held job #{i} that the owner marks failed."),
                )
                assert res.status_code == 202
                active_ids.append(res.json()["id"])
            # All three provider calls are now pending at the gate.
            await asyncio.wait_for(all_entered.wait(), timeout=10.0)

            before = await client.post(
                "/api/v1/generations",
                headers=_auth(user_a.token),
                json=_gen_body(kit_a, brief="Fourth job before the status writes."),
            )
            assert before.status_code == 429
            assert before.json()["error"]["code"] == "rate_limited.concurrent"

            # The owner closes all three rows directly through PostgREST, under RLS.
            db = user_db_for(user_a.id, SecretStr(user_a.token), integration_settings)
            try:
                updated = await (
                    db.table("generations")
                    .update(
                        {
                            "status": "failed",
                            "stage": None,
                            "finished_at": datetime.now(UTC).isoformat(),
                        }
                    )
                    .in_("id", active_ids)
                    .execute()
                )
                assert len(updated.data) == 3
            finally:
                await db.aclose()

            assert not release.is_set()  # the provider calls are still pending
            after = await client.post(
                "/api/v1/generations",
                headers=_auth(user_a.token),
                json=_gen_body(kit_a, brief="Fourth job after the status writes."),
            )
            assert after.status_code == 429
            assert after.headers["Retry-After"] == "10"
            assert after.json()["error"]["code"] == "rate_limited.concurrent"
        finally:
            release.set()


async def test_retry_runs_a_row_admitted_without_a_job(
    api: httpx.AsyncClient,
    integration_settings: Settings,
    user_a: TestUser,
) -> None:
    """Admission committed but no task (lost response, or a direct RPC): the retry runs it."""
    kit_a = await _create_kit(api, user_a)
    await _save_key(api, user_a, "gemini", "fake-ok")
    key = f"idem-orphan-{uuid4().hex[:8]}"
    body = _gen_body(kit_a, output="caption", image_model=None)

    # Admit the row the way the API would, but never hand it to a task.
    req = GenerationCreate.model_validate(body)
    db = user_db_for(user_a.id, SecretStr(user_a.token), integration_settings)
    try:
        resp = await db.rpc(
            "start_generation",
            {
                "p_row": {
                    "id": str(uuid4()),
                    "brand_kit_id": kit_a,
                    "brand_kit_snapshot": {"id": kit_a, "name": "Safeguards Kit"},
                    "platform": "instagram",
                    "provider": "gemini",
                    "text_model": "fake-text-gemini",
                    "image_model": None,
                    "brief": body["brief"],
                    "goal": body["goal"],
                    "call_to_action": None,
                    "include_hashtags": True,
                    "output": "caption",
                    "logo_overlay": None,
                    "prompt_version": "v1",
                },
                "p_idempotency_key": key,
                "p_request_hash": request_hash_for(GENERATION_CREATE_SCOPE, req),
            },
        ).execute()
    finally:
        await db.aclose()
    orphan_id = resp.data["generation"]["id"]
    assert resp.data["generation"]["status"] == "queued"

    retry = await api.post("/api/v1/generations", headers=_auth(user_a.token, key), json=body)
    assert retry.status_code == 202
    assert retry.headers.get("Idempotent-Replayed") == "true"
    assert retry.json()["id"] == orphan_id
    final = await wait_terminal(api, user_a.token, orphan_id)
    assert final["status"] == "succeeded"


async def test_concurrent_race_at_9_starts_allows_exactly_one_202(
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_a = await _create_kit(api, user_a)
    await _save_key(api, user_a, "gemini", "fake-ok")

    for i in range(9):
        res = await api.post(
            "/api/v1/generations",
            headers=_auth(user_a.token),
            json=_gen_body(
                kit_a,
                output="caption",
                image_model=None,
                brief=f"Race prep brief #{i} enough chars.",
            ),
        )
        assert res.status_code == 202
        await wait_terminal(api, user_a.token, res.json()["id"])

    r1, r2 = await asyncio.gather(
        api.post(
            "/api/v1/generations",
            headers=_auth(user_a.token),
            json=_gen_body(
                kit_a, output="caption", image_model=None, brief="Race contender one brief."
            ),
        ),
        api.post(
            "/api/v1/generations",
            headers=_auth(user_a.token),
            json=_gen_body(
                kit_a, output="caption", image_model=None, brief="Race contender two brief."
            ),
        ),
    )
    statuses = sorted([r1.status_code, r2.status_code])
    assert statuses == [202, 429]
    winner = r1 if r1.status_code == 202 else r2
    await wait_terminal(api, user_a.token, winner.json()["id"])


async def test_limits_and_idempotency_survive_app_restart(
    integration_settings: Settings,
    user_a: TestUser,
) -> None:
    key_before = f"idem-restart-{uuid4().hex[:8]}"
    app1 = create_app(integration_settings)
    async with (
        app1.router.lifespan_context(app1),
        httpx.AsyncClient(transport=ASGITransport(app=app1), base_url="http://test") as client1,
    ):
        kit_a = await _create_kit(client1, user_a)
        await _save_key(client1, user_a, "gemini", "fake-ok")
        body = _gen_body(kit_a, output="caption", image_model=None)

        first = await client1.post(
            "/api/v1/generations",
            headers=_auth(user_a.token, key_before),
            json=body,
        )
        assert first.status_code == 202
        gen_id = first.json()["id"]
        await wait_terminal(client1, user_a.token, gen_id)

        for i in range(9):
            res = await client1.post(
                "/api/v1/generations",
                headers=_auth(user_a.token),
                json=_gen_body(
                    kit_a,
                    output="caption",
                    image_model=None,
                    brief=f"Restart prep #{i} enough text.",
                ),
            )
            assert res.status_code == 202
            await wait_terminal(client1, user_a.token, res.json()["id"])

    # Simulate restart with a fresh FastAPI app instance.
    app2 = create_app(integration_settings)
    async with (
        app2.router.lifespan_context(app2),
        httpx.AsyncClient(transport=ASGITransport(app=app2), base_url="http://test") as client2,
    ):
        over = await client2.post(
            "/api/v1/generations",
            headers=_auth(user_a.token),
            json=_gen_body(kit_a, output="caption", image_model=None),
        )
        assert over.status_code == 429
        assert over.json()["error"]["code"] == "rate_limited.per_minute"

        replay = await client2.post(
            "/api/v1/generations",
            headers=_auth(user_a.token, key_before),
            json=body,
        )
        assert replay.status_code == 202
        assert replay.json()["id"] == gen_id
        assert replay.headers.get("Idempotent-Replayed") == "true"


async def test_token_under_360s_401_then_fresh_token_with_same_key_creates_once(
    integration_settings: Settings,
    api: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_a = await _create_kit(api, user_a)
    await _save_key(api, user_a, "gemini", "fake-ok")
    key = f"idem-refresh-{uuid4().hex[:8]}"
    body = _gen_body(kit_a, output="caption", image_model=None)

    local_jwt_secret = "super-secret-jwt-token-with-at-least-32-characters-long"
    hs_settings = integration_settings.model_copy(
        update={
            "jwt_mode": "hs256",
            "supabase_jwt_secret": SecretStr(local_jwt_secret),
        }
    )
    hs_app = create_app(hs_settings)
    now = datetime.now(UTC)
    short_token = jwt.encode(
        {
            "sub": str(user_a.id),
            "email": user_a.email,
            "aud": "authenticated",
            "iss": f"{str(integration_settings.supabase_url).rstrip('/')}/auth/v1",
            "role": "authenticated",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(seconds=300)).timestamp()),
        },
        local_jwt_secret,
        algorithm="HS256",
    )

    async with (
        hs_app.router.lifespan_context(hs_app),
        httpx.AsyncClient(transport=ASGITransport(app=hs_app), base_url="http://test") as hclient,
    ):
        r1 = await hclient.post(
            "/api/v1/generations",
            headers=_auth(short_token, key),
            json=body,
        )
        assert r1.status_code == 401
        assert r1.json()["error"]["code"] == "auth.token_expired"

    db = user_db_for(user_a.id, SecretStr(user_a.token), integration_settings)
    try:
        before_rows = (
            await db.table("generations").select("id").eq("idempotency_key", key).execute()
        ).data
        assert before_rows == []
    finally:
        await db.aclose()

    # Retry with fresh token and the same Idempotency-Key -> 202 created, then replay.
    r2 = await api.post("/api/v1/generations", headers=_auth(user_a.token, key), json=body)
    assert r2.status_code == 202
    assert "Idempotent-Replayed" not in r2.headers
    gen_id = r2.json()["id"]
    await wait_terminal(api, user_a.token, gen_id)

    r3 = await api.post("/api/v1/generations", headers=_auth(user_a.token, key), json=body)
    assert r3.status_code == 202
    assert r3.headers.get("Idempotent-Replayed") == "true"
    assert r3.json()["id"] == gen_id


async def test_pg_cron_sweeps_stale_running_generation_within_75s(
    api: httpx.AsyncClient,
    supabase_admin: httpx.AsyncClient,
    user_a: TestUser,
) -> None:
    kit_a = await _create_kit(api, user_a)
    stale_id = str(uuid4())
    six_min_ago = (datetime.now(UTC) - timedelta(minutes=6)).isoformat()

    insert_res = await supabase_admin.post(
        "/rest/v1/generations",
        headers={"Prefer": "return=representation"},
        json={
            "id": stale_id,
            "user_id": str(user_a.id),
            "brand_kit_id": kit_a,
            "brand_kit_snapshot": {"id": kit_a, "name": "Safeguards Kit"},
            "platform": "instagram",
            "provider": "gemini",
            "text_model": "fake-text-gemini",
            "image_model": "fake-image-gemini",
            "brief": "Stale running generation for cron sweep test.",
            "goal": "awareness",
            "include_hashtags": True,
            "output": "caption_and_image",
            "prompt_version": "v1",
            "status": "running",
            "stage": "caption",
            "created_at": six_min_ago,
            "started_at": six_min_ago,
            "updated_at": six_min_ago,
        },
    )
    assert insert_res.status_code == 201, insert_res.text

    # Poll every 5s up to 75s until pg_cron ticks and sweeps the row.
    deadline = asyncio.get_running_loop().time() + 75.0
    last_body: dict[str, Any] = {}
    while asyncio.get_running_loop().time() < deadline:
        get_res = await api.get(f"/api/v1/generations/{stale_id}", headers=_auth(user_a.token))
        assert get_res.status_code == 200
        last_body = get_res.json()
        if last_body["status"] == "failed":
            break
        await asyncio.sleep(5.0)
    else:
        pytest.fail(f"pg_cron did not sweep stale generation within 75s: {last_body}")

    assert last_body["stage"] is None
    assert last_body["error"]["code"] == "generation.interrupted"
    assert last_body["error"]["message"] == "This generation was interrupted. Please try again."
