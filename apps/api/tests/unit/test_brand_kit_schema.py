"""Unit tests for BrandKitCreate and BrandKitUpdate validation via TestClient (T008, T016)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.auth.deps import CurrentUser, get_current_user
from app.config import Settings
from app.main import create_app
from app.schemas.brand_kits import BrandKitCreate, BrandKitOut, BrandKitUpdate
from app.services.brand_kits import get_brand_kit_service


def _make_settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="development",
        supabase_url="http://127.0.0.1:54321",  # type: ignore[arg-type]
        supabase_anon_key="anon-key",  # type: ignore[arg-type]
        supabase_service_role_key="service-role-key",  # type: ignore[arg-type]
        database_url="postgresql://postgres:postgres@127.0.0.1:54322/postgres",  # type: ignore[arg-type]
        cors_origins=["http://localhost:3000"],
        git_sha="bk-schema-test",
    )


def _fake_user() -> CurrentUser:
    return CurrentUser(
        id=uuid4(),
        email="user@example.com",
        access_token=SecretStr("test-token-value"),
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )


class _StubBrandKitService:
    def __init__(self) -> None:
        self.last_create: BrandKitCreate | None = None
        self.last_update: BrandKitUpdate | None = None

    async def create(self, payload: BrandKitCreate) -> BrandKitOut:
        self.last_create = payload
        now = datetime.now(UTC)
        return BrandKitOut.model_validate(
            {
                "id": uuid4(),
                "name": payload.name,
                "colors": [c.model_dump() for c in payload.colors],
                "fonts": payload.fonts.model_dump(),
                "logos": [],
                "created_at": now,
                "updated_at": now,
            }
        )

    async def update(self, kit_id: Any, payload: BrandKitUpdate) -> BrandKitOut:
        self.last_update = payload
        now = datetime.now(UTC)
        return BrandKitOut.model_validate(
            {
                "id": kit_id,
                "name": payload.name or "Existing",
                "colors": (
                    [c.model_dump() for c in payload.colors]
                    if payload.colors is not None
                    else [{"hex": "#112233", "label": None, "role": "primary"}]
                ),
                "fonts": (
                    payload.fonts.model_dump()
                    if payload.fonts is not None
                    else {
                        "heading": {"family": "Inter", "fallback": "sans-serif"},
                        "body": {"family": "Inter", "fallback": "sans-serif"},
                    }
                ),
                "logos": [],
                "created_at": now,
                "updated_at": now,
            }
        )


def _valid_payload(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "name": "Acme Brand",
        "colors": [
            {"hex": "#1a2b3c", "label": "Primary Blue", "role": "primary"},
            {"hex": "#ffffff", "label": "Canvas", "role": "background"},
        ],
        "fonts": {
            "heading": {"family": "Playfair Display", "fallback": "serif"},
            "body": {"family": "Inter", "fallback": "sans-serif"},
        },
    }
    base.update(overrides)
    return base


def _client_with_stub() -> tuple[TestClient, _StubBrandKitService]:
    stub = _StubBrandKitService()
    app = create_app(_make_settings())
    app.dependency_overrides[get_current_user] = _fake_user
    app.dependency_overrides[get_brand_kit_service] = lambda: stub
    return TestClient(app), stub


def test_bad_hex_names_field() -> None:
    client, _ = _client_with_stub()
    resp = client.post(
        "/api/v1/brand-kits",
        json=_valid_payload(colors=[{"hex": "#12345G", "role": "primary"}]),
    )
    assert resp.status_code == 422
    err = resp.json()["error"]
    assert err["code"] == "validation.failed"
    assert err["details"]["fields"]["colors.0.hex"] == "Use a color like #1A2B3C."


def test_two_primaries_names_colors() -> None:
    client, _ = _client_with_stub()
    resp = client.post(
        "/api/v1/brand-kits",
        json=_valid_payload(
            colors=[
                {"hex": "#111111", "role": "primary"},
                {"hex": "#222222", "role": "primary"},
            ]
        ),
    )
    assert resp.status_code == 422
    err = resp.json()["error"]
    assert err["code"] == "validation.failed"
    assert err["details"]["fields"]["colors"] == "Choose exactly one primary color."


def test_zero_primaries_names_colors() -> None:
    client, _ = _client_with_stub()
    resp = client.post(
        "/api/v1/brand-kits",
        json=_valid_payload(colors=[{"hex": "#111111", "role": "secondary"}]),
    )
    assert resp.status_code == 422
    err = resp.json()["error"]
    assert err["code"] == "validation.failed"
    assert err["details"]["fields"]["colors"] == "Choose exactly one primary color."


@pytest.mark.parametrize("count", [0, 11])
def test_color_count_bounds_rejected(count: int) -> None:
    client, _ = _client_with_stub()
    colors = [
        {"hex": "#111111", "role": "primary" if i == 0 else "secondary"} for i in range(count)
    ]
    resp = client.post("/api/v1/brand-kits", json=_valid_payload(colors=colors))
    assert resp.status_code == 422
    err = resp.json()["error"]
    assert err["code"] == "validation.failed"
    assert "colors" in err["details"]["fields"]


@pytest.mark.parametrize("bad_name", ["", "   ", "a" * 61, f" {'a' * 61} "])
def test_blank_or_overlong_name_rejected(bad_name: str) -> None:
    client, _ = _client_with_stub()
    resp = client.post("/api/v1/brand-kits", json=_valid_payload(name=bad_name))
    assert resp.status_code == 422
    err = resp.json()["error"]
    assert err["code"] == "validation.failed"
    assert "name" in err["details"]["fields"]


def test_name_trimmed_and_hex_uppercased() -> None:
    client, stub = _client_with_stub()
    resp = client.post(
        "/api/v1/brand-kits",
        json=_valid_payload(
            name="  Acme Studio  ",
            colors=[{"hex": "#a1b2c3", "label": "  Main  ", "role": "primary"}],
        ),
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["name"] == "Acme Studio"
    assert body["colors"][0]["hex"] == "#A1B2C3"
    assert body["colors"][0]["label"] == "Main"
    assert stub.last_create is not None
    assert stub.last_create.name == "Acme Studio"


def test_label_over_40_chars_rejected() -> None:
    client, _ = _client_with_stub()
    resp = client.post(
        "/api/v1/brand-kits",
        json=_valid_payload(colors=[{"hex": "#112233", "label": "x" * 41, "role": "primary"}]),
    )
    assert resp.status_code == 422
    err = resp.json()["error"]
    assert err["code"] == "validation.failed"
    assert "colors.0.label" in err["details"]["fields"]


def test_blank_label_stored_as_null() -> None:
    client, stub = _client_with_stub()
    resp = client.post(
        "/api/v1/brand-kits",
        json=_valid_payload(colors=[{"hex": "#112233", "label": "   ", "role": "primary"}]),
    )
    assert resp.status_code == 201
    assert resp.json()["colors"][0]["label"] is None
    assert stub.last_create is not None
    assert stub.last_create.colors[0].label is None


@pytest.mark.parametrize("bad_family", ["", "   ", "f" * 61])
def test_font_family_validation(bad_family: str) -> None:
    client, _ = _client_with_stub()
    resp = client.post(
        "/api/v1/brand-kits",
        json=_valid_payload(
            fonts={
                "heading": {"family": bad_family, "fallback": "serif"},
                "body": {"family": "Inter", "fallback": "sans-serif"},
            }
        ),
    )
    assert resp.status_code == 422
    err = resp.json()["error"]
    assert err["code"] == "validation.failed"
    assert "fonts.heading.family" in err["details"]["fields"]


def test_unknown_role_or_fallback_rejected() -> None:
    client, _ = _client_with_stub()
    resp = client.post(
        "/api/v1/brand-kits",
        json=_valid_payload(
            colors=[{"hex": "#112233", "role": "tertiary"}],
            fonts={
                "heading": {"family": "Inter", "fallback": "cursive"},
                "body": {"family": "Inter", "fallback": "sans-serif"},
            },
        ),
    )
    assert resp.status_code == 422
    fields = resp.json()["error"]["details"]["fields"]
    assert "colors.0.role" in fields
    assert "fonts.heading.fallback" in fields


def test_patch_empty_body_and_explicit_null_rejected() -> None:
    client, _ = _client_with_stub()
    kit_id = uuid4()

    empty_resp = client.patch(f"/api/v1/brand-kits/{kit_id}", json={})
    assert empty_resp.status_code == 422
    assert empty_resp.json()["error"]["code"] == "validation.failed"

    for field_name in ("name", "colors", "fonts"):
        null_resp = client.patch(f"/api/v1/brand-kits/{kit_id}", json={field_name: None})
        assert null_resp.status_code == 422
        err = null_resp.json()["error"]
        assert err["code"] == "validation.failed"
        assert field_name in err["details"]["fields"]


def test_patch_validates_whole_colors_trims_name_and_requires_both_fonts() -> None:
    client, stub = _client_with_stub()
    kit_id = uuid4()

    bad_colors = client.patch(
        f"/api/v1/brand-kits/{kit_id}",
        json={
            "colors": [
                {"hex": "#111111", "role": "primary"},
                {"hex": "#222222", "role": "primary"},
            ]
        },
    )
    assert bad_colors.status_code == 422
    assert (
        bad_colors.json()["error"]["details"]["fields"]["colors"]
        == "Choose exactly one primary color."
    )

    partial_fonts = client.patch(
        f"/api/v1/brand-kits/{kit_id}",
        json={"fonts": {"heading": {"family": "Inter", "fallback": "sans-serif"}}},
    )
    assert partial_fonts.status_code == 422
    assert "fonts.body" in partial_fonts.json()["error"]["details"]["fields"]

    trimmed = client.patch(f"/api/v1/brand-kits/{kit_id}", json={"name": "  Renamed  "})
    assert trimmed.status_code == 200
    assert trimmed.json()["name"] == "Renamed"
    assert stub.last_update is not None
    assert stub.last_update.name == "Renamed"
