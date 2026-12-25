"""Tests for uniform ErrorEnvelope and leak prevention (API-AC1, API-AC2, API-R7, API-R9)."""

from __future__ import annotations

import re
from uuid import uuid4

from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field, SecretStr

from app.config import Settings
from app.errors import (
    ASSET_NOT_FOUND,
    ASSET_TOO_LARGE,
    ASSET_UNSUPPORTED_TYPE,
    BRAND_KIT_LIMIT_REACHED,
    BRAND_KIT_LOGO_MISSING,
    BRAND_KIT_LOGO_MISSING_MESSAGE,
    BRAND_KIT_NAME_TAKEN,
    BRAND_KIT_NOT_FOUND,
    CONTENT_SOURCE_DELETED,
    CONTENT_SOURCE_DELETED_MESSAGE,
    CREDENTIALS_BAD_FORMAT,
    CREDENTIALS_INVALID,
    CREDENTIALS_MESSAGES,
    CREDENTIALS_MISSING,
    CREDENTIALS_NOT_FOUND,
    ERROR_CODE_CATALOG,
    GENERATION_INTERRUPTED,
    GENERATION_INTERRUPTED_MESSAGE,
    IDEMPOTENCY_KEY_REUSED,
    IDEMPOTENCY_KEY_REUSED_MESSAGE,
    MODEL_DISABLED,
    MODEL_PROVIDER_MISMATCH,
    MODEL_UNKNOWN,
    NOT_IMPLEMENTED,
    PROVIDER_VERIFY_UNREACHABLE_SAVE_MESSAGE,
    ApiError,
)
from app.main import create_app
from app.schemas.common import ErrorBody


def _make_settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="development",
        supabase_url="http://127.0.0.1:54321",  # type: ignore[arg-type]
        supabase_anon_key="anon-key",  # type: ignore[arg-type]
        supabase_service_role_key="service-role-key",  # type: ignore[arg-type]
        database_url="postgresql://postgres:postgres@127.0.0.1:54322/postgres",  # type: ignore[arg-type]
        cors_origins=["http://localhost:3000"],
        git_sha="error-test",
    )


class _ColorInput(BaseModel):
    hex: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")


class _TestModelPayload(BaseModel):
    name: str = Field(min_length=1)
    api_key: SecretStr = Field(min_length=20)
    colors: list[_ColorInput] = Field(default_factory=list)


def _create_test_app() -> FastAPI:
    app = create_app(_make_settings())
    test_router = APIRouter(prefix="/api/v1/_test")

    @test_router.get("/not-found")
    def raise_not_found() -> None:
        raise ApiError(404, "brand_kit.not_found", "Brand Kit not found.")

    @test_router.post("/model")
    def validate_model(payload: _TestModelPayload) -> dict[str, str]:
        return {"name": payload.name}

    @test_router.get("/boom")
    def raise_boom() -> None:
        raise RuntimeError("secret sk-abc123")

    @test_router.get("/rate-limited")
    def raise_rate_limited() -> None:
        raise ApiError(
            429,
            "rate_limited.per_minute",
            "Too many requests.",
            headers={"Retry-After": "60"},
        )

    app.include_router(test_router)
    return app


def test_api_error_uses_envelope_and_request_id_api_ac1_api_ac2() -> None:
    """API-AC1, API-AC2: ApiError returns ErrorEnvelope with matching X-Request-ID."""
    client = TestClient(_create_test_app())
    response = client.get("/api/v1/_test/not-found")

    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "brand_kit.not_found"
    assert body["error"]["message"] == "Brand Kit not found."
    assert body["error"]["details"] == {}
    assert body["error"]["request_id"] == response.headers["X-Request-ID"]


def test_validation_error_names_fields_without_echoing_values_api_r7_api_r9() -> None:
    """API-R7, API-R9: 422 validation.failed lists dotted field paths without submitted values."""
    client = TestClient(_create_test_app())
    secret_input = "sk-proj-SECRETSECRETSECRET"
    response = client.post(
        "/api/v1/_test/model",
        json={
            "name": "",
            "api_key": secret_input,
            "colors": [{"hex": "badhex"}],
        },
    )

    assert response.status_code == 422
    assert secret_input not in response.text
    assert "badhex" not in response.text
    body = response.json()["error"]
    assert body["code"] == "validation.failed"
    assert body["request_id"] == response.headers["X-Request-ID"]
    fields = body["details"]["fields"]
    assert "name" in fields
    assert "colors.0.hex" in fields


def test_malformed_json_returns_400_request_malformed() -> None:
    """FR-007: Invalid JSON body returns 400 request.malformed."""
    client = TestClient(_create_test_app())
    response = client.post(
        "/api/v1/_test/model",
        content="{not json",
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 400
    body = response.json()["error"]
    assert body["code"] == "request.malformed"
    assert body["request_id"] == response.headers["X-Request-ID"]


def test_unknown_route_and_wrong_method_use_envelope() -> None:
    """FR-007: Unknown routes return 404 route.not_found; wrong method returns 405."""
    client = TestClient(_create_test_app())

    not_found = client.get("/api/v1/no-such-route")
    assert not_found.status_code == 404
    assert not_found.json()["error"]["code"] == "route.not_found"
    assert not_found.json()["error"]["request_id"] == not_found.headers["X-Request-ID"]

    wrong_method = client.post("/api/v1/health")
    assert wrong_method.status_code == 405
    assert wrong_method.json()["error"]["code"] == "method.not_allowed"
    assert wrong_method.json()["error"]["request_id"] == wrong_method.headers["X-Request-ID"]


def test_unhandled_exception_hides_secret_and_traceback_us2_ac3_api_r9() -> None:
    """US2-AC3, API-R9: Unhandled RuntimeError returns 500 internal.error cleanly."""
    client = TestClient(_create_test_app())
    response = client.get("/api/v1/_test/boom")

    assert response.status_code == 500
    assert "sk-abc123" not in response.text
    assert "Traceback" not in response.text
    body = response.json()["error"]
    assert body["code"] == "internal.error"
    assert body["request_id"] == response.headers["X-Request-ID"]


def test_rate_limited_preserves_retry_after_header_fr_007() -> None:
    """FR-007: 429 error preserves Retry-After header alongside ErrorEnvelope."""
    client = TestClient(_create_test_app())
    response = client.get("/api/v1/_test/rate-limited")

    assert response.status_code == 429
    assert response.headers["Retry-After"] == "60"
    assert response.json()["error"]["code"] == "rate_limited.per_minute"


def test_error_code_catalog_constants_match_schema_pattern() -> None:
    """Shared error-code constants pass ErrorBody validation and dotted format."""
    dotted_re = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$")
    rid = uuid4()
    for expected_cred_code in (
        CREDENTIALS_BAD_FORMAT,
        CREDENTIALS_MISSING,
        CREDENTIALS_INVALID,
        CREDENTIALS_NOT_FOUND,
    ):
        assert expected_cred_code in ERROR_CODE_CATALOG
        assert expected_cred_code in CREDENTIALS_MESSAGES
    assert (
        PROVIDER_VERIFY_UNREACHABLE_SAVE_MESSAGE
        == "Your key was saved, but we couldn't reach the provider. Try again."
    )
    for expected_model_code in (
        MODEL_UNKNOWN,
        MODEL_DISABLED,
        MODEL_PROVIDER_MISMATCH,
    ):
        assert expected_model_code in ERROR_CODE_CATALOG
    assert MODEL_UNKNOWN == "model.unknown"
    assert MODEL_DISABLED == "model.disabled"
    assert MODEL_PROVIDER_MISMATCH == "model.provider_mismatch"
    for expected_brand_kit_code in (
        BRAND_KIT_NOT_FOUND,
        BRAND_KIT_LIMIT_REACHED,
        BRAND_KIT_NAME_TAKEN,
    ):
        assert expected_brand_kit_code in ERROR_CODE_CATALOG
    assert BRAND_KIT_NOT_FOUND == "brand_kit.not_found"
    assert BRAND_KIT_LIMIT_REACHED == "brand_kit.limit_reached"
    assert BRAND_KIT_NAME_TAKEN == "brand_kit.name_taken"
    assert IDEMPOTENCY_KEY_REUSED == "idempotency.key_reused"
    assert IDEMPOTENCY_KEY_REUSED in ERROR_CODE_CATALOG
    assert IDEMPOTENCY_KEY_REUSED_MESSAGE == (
        "This request key was already used for a different request."
    )
    assert GENERATION_INTERRUPTED == "generation.interrupted"
    assert GENERATION_INTERRUPTED in ERROR_CODE_CATALOG
    assert GENERATION_INTERRUPTED_MESSAGE == "This generation was interrupted. Please try again."
    assert CONTENT_SOURCE_DELETED == "content.source_deleted"
    assert CONTENT_SOURCE_DELETED in ERROR_CODE_CATALOG
    assert (
        CONTENT_SOURCE_DELETED_MESSAGE
        == "The original post was deleted while this version was being made."
    )
    # Feature 011: an overlay names a logo the kit doesn't have.
    assert BRAND_KIT_LOGO_MISSING == "brand_kit.logo_missing"
    assert BRAND_KIT_LOGO_MISSING in ERROR_CODE_CATALOG
    assert BRAND_KIT_LOGO_MISSING_MESSAGE == (
        "This Brand Kit doesn't have the selected logo. Upload it or choose another logo."
    )
    for expected_asset_code in (
        ASSET_TOO_LARGE,
        ASSET_UNSUPPORTED_TYPE,
        ASSET_NOT_FOUND,
    ):
        assert expected_asset_code in ERROR_CODE_CATALOG
    assert ASSET_TOO_LARGE == "asset.too_large"
    assert ASSET_UNSUPPORTED_TYPE == "asset.unsupported_type"
    assert ASSET_NOT_FOUND == "asset.not_found"
    for code in ERROR_CODE_CATALOG:
        body = ErrorBody(code=code, message="Example error.", request_id=rid)
        assert body.code == code
        if code != NOT_IMPLEMENTED:
            assert dotted_re.match(code), f"{code} must match dotted error code pattern"


def test_rate_limited_per_minute_message_uses_singular_for_one_second() -> None:
    from app.errors import rate_limited_per_minute_message

    assert rate_limited_per_minute_message(1).endswith("Try again in 1 second.")
    assert rate_limited_per_minute_message(12).endswith("Try again in 12 seconds.")


def test_sweeper_sql_message_matches_error_catalog() -> None:
    """The pg_cron sweeper writes its message in SQL; it must not drift from the catalog."""
    from pathlib import Path

    migration = (
        Path(__file__).resolve().parents[4]
        / "supabase"
        / "migrations"
        / "20261212006000_generation_safeguards.sql"
    ).read_text(encoding="utf-8")
    assert f'"code":"{GENERATION_INTERRUPTED}"' in migration
    assert f'"message":"{GENERATION_INTERRUPTED_MESSAGE}"' in migration
