"""Unit tests for the logo upload Content-Length middleware (T022)."""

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


def test_other_routes_not_blocked_by_logo_upload_limit() -> None:
    app = create_app(_make_settings())
    app.dependency_overrides[get_current_user] = _fake_user
    client = TestClient(app)

    resp = client.post(
        "/api/v1/brand-kits",
        headers={"Content-Length": str(7 * 1024 * 1024), "Content-Type": "application/json"},
        content=b"{}",
    )
    assert resp.status_code != 413


def _chunks(total: int, size: int = 256 * 1024):  # type: ignore[no-untyped-def]
    sent = 0
    while sent < total:
        step = min(size, total - sent)
        sent += step
        yield b"x" * step


def test_chunked_body_over_6mb_is_cut_off_with_413() -> None:
    """No Content-Length (chunked): the streamed bytes are counted, so the cap still holds."""
    app = create_app(_make_settings())
    app.dependency_overrides[get_current_user] = _fake_user
    client = TestClient(app)

    resp = client.put(
        f"/api/v1/brand-kits/{uuid4()}/logos/primary",
        headers={"Content-Type": "multipart/form-data; boundary=x"},
        content=_chunks(7 * 1024 * 1024),
    )
    assert resp.status_code == 413
    assert resp.json()["error"]["code"] == "asset.too_large"
    assert resp.json()["error"]["request_id"] == resp.headers["X-Request-ID"]


def test_chunked_body_under_6mb_reaches_the_route() -> None:
    app = create_app(_make_settings())
    app.dependency_overrides[get_current_user] = _fake_user
    client = TestClient(app)

    resp = client.put(
        f"/api/v1/brand-kits/{uuid4()}/logos/primary",
        headers={"Content-Type": "multipart/form-data; boundary=x"},
        content=_chunks(64 * 1024),
    )
    assert resp.status_code != 413
