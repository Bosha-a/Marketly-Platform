"""Unit tests for the logo upload body-size middleware (T022)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi import APIRouter
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.auth.deps import CurrentUser, get_current_user
from app.config import Settings
from app.main import create_app


def _make_settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="development",
        supabase_url="http://127.0.0.1:54321",  # type: ignore[arg-type]
        supabase_anon_key="anon-key",  # type: ignore[arg-type]
        supabase_service_role_key="service-role-key",  # type: ignore[arg-type]
        database_url="postgresql://postgres:postgres@127.0.0.1:54322/postgres",  # type: ignore[arg-type]
        cors_origins=["http://localhost:3000"],
        git_sha="upload-limit-test",
    )


def _fake_user() -> CurrentUser:
    return CurrentUser(
        id=uuid4(),
        email="user@example.com",
        access_token=SecretStr("test-token-value"),
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )


def test_content_length_over_6mb_rejected_before_reading_body() -> None:
    app = create_app(_make_settings())
    app.dependency_overrides[get_current_user] = _fake_user

    called = False
    probe_router = APIRouter()

    @probe_router.put("/api/v1/brand-kits/{brand_kit_id}/logos/{logo_kind}")
    async def _never_reached() -> dict[str, str]:
        nonlocal called
        called = True
        return {}

    # Inspect middleware directly in front of a probe app by testing the real app first:
    client = TestClient(app)
    kit_id = uuid4()
    resp = client.put(
        f"/api/v1/brand-kits/{kit_id}/logos/primary",
        headers={"Content-Length": str(6 * 1024 * 1024 + 1)},
        content=b"tiny",
    )
    assert resp.status_code == 413
    assert resp.json()["error"]["code"] == "asset.too_large"
    assert resp.json()["error"]["request_id"] == resp.headers["X-Request-ID"]
    assert called is False


def test_other_routes_are_capped_before_sign_in_is_checked() -> None:
    client = TestClient(create_app(_make_settings()))
    resp = client.post(
        "/api/v1/brand-kits",
        headers={"Content-Type": "application/json"},
        content=b"x" * (512 * 1024 + 1),
    )
    assert resp.status_code == 413  # not 401: no token was sent
    assert resp.json()["error"]["code"] == "request.too_large"


def test_body_at_the_cap_reaches_the_sign_in_check() -> None:
    client = TestClient(create_app(_make_settings()))
    resp = client.post(
        "/api/v1/brand-kits",
        headers={"Content-Type": "application/json"},
        content=b'"' + b"x" * (512 * 1024 - 2) + b'"',
    )
    assert resp.status_code == 401


def test_streamed_messages_each_under_the_cap_are_cut_off_once_their_total_passes_it() -> None:
    """Drive the middleware directly: seven 1 MB messages, no Content-Length, and a probe app
    that consumes the whole body. The total, not any single message, trips the cap."""
    import anyio

    from app.middleware.upload_limit import MAX_LOGO_UPLOAD_BODY_BYTES, BodyLimitMiddleware

    chunk = b"x" * (1024 * 1024)
    assert len(chunk) < MAX_LOGO_UPLOAD_BODY_BYTES
    messages = [{"type": "http.request", "body": chunk, "more_body": True} for _ in range(7)]
    messages[-1]["more_body"] = False
    consumed = 0

    async def probe(scope, receive, send):  # type: ignore[no-untyped-def]
        nonlocal consumed
        while True:
            message = await receive()
            consumed += len(message.get("body", b""))
            if not message.get("more_body"):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    async def receive():  # type: ignore[no-untyped-def]
        return messages.pop(0)

    sent: list[dict[str, object]] = []

    async def send(message):  # type: ignore[no-untyped-def]
        sent.append(message)

    scope = {
        "type": "http",
        "method": "PUT",
        "path": f"/api/v1/brand-kits/{uuid4()}/logos/primary",
        "headers": [(b"content-type", b"multipart/form-data; boundary=x")],
    }
    anyio.run(BodyLimitMiddleware(probe), scope, receive, send)

    assert sent[0]["status"] == 413
    assert consumed <= MAX_LOGO_UPLOAD_BODY_BYTES
    # The 7th message pushes the total past 6 MB: the app never sees it.
    assert consumed == 6 * len(chunk)
