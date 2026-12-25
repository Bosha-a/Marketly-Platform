"""Contract tests for the 23 v1 catalog operations (US1-AC1, FR-002, FR-014, API-R15)."""

from __future__ import annotations

from typing import Any

import pytest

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
        git_sha="contract-test",
    )


CATALOG: list[tuple[str, str, int, tuple[int, ...], bool, bool]] = [
    ("get", "/api/v1/health", 200, (), False, False),
    ("get", "/api/v1/health/ready", 200, (503,), True, False),
    ("get", "/api/v1/me", 200, (401,), False, False),
    ("get", "/api/v1/credentials", 200, (401,), False, False),
    ("put", "/api/v1/credentials/{provider}", 200, (401, 404, 422, 502), False, False),
    ("post", "/api/v1/credentials/{provider}/verify", 200, (401, 404, 409, 502), False, False),
    ("delete", "/api/v1/credentials/{provider}", 204, (401, 404), False, False),
    ("get", "/api/v1/models", 200, (401, 422), False, False),
    ("get", "/api/v1/brand-kits", 200, (400, 401, 422), False, False),
    ("post", "/api/v1/brand-kits", 201, (401, 409, 422), False, False),
    ("get", "/api/v1/brand-kits/{brand_kit_id}", 200, (401, 404), False, False),
    ("patch", "/api/v1/brand-kits/{brand_kit_id}", 200, (401, 404, 409, 422), False, False),
    ("delete", "/api/v1/brand-kits/{brand_kit_id}", 204, (401, 404), False, False),
    (
        "put",
        "/api/v1/brand-kits/{brand_kit_id}/logos/{logo_kind}",
        200,
        (401, 404, 413, 415, 422),
        False,
        False,
    ),
    (
        "delete",
        "/api/v1/brand-kits/{brand_kit_id}/logos/{logo_kind}",
        204,
        (401, 404),
        False,
        False,
    ),
    ("post", "/api/v1/generations", 202, (401, 404, 409, 422, 429), False, True),
    ("get", "/api/v1/generations/{generation_id}", 200, (401, 404), False, False),
    ("post", "/api/v1/generations/{generation_id}/cancel", 200, (401, 404, 409), False, False),
    ("get", "/api/v1/content", 200, (400, 401, 422), False, False),
    ("get", "/api/v1/content/{content_id}", 200, (401, 404), False, False),
    ("patch", "/api/v1/content/{content_id}", 200, (401, 404, 422), False, False),
    ("delete", "/api/v1/content/{content_id}", 204, (401, 404), False, False),
    (
        "post",
        "/api/v1/content/{content_id}/regenerate",
        202,
        (401, 404, 409, 422, 429),
        False,
        True,
    ),
]


def _openapi() -> dict[str, Any]:
    return create_app(_make_settings()).openapi()


def test_all_paths_start_with_v1_prefix_fr_003() -> None:
    """FR-003: Every published path starts with /api/v1 and matches the catalog."""
    paths = _openapi()["paths"]
    assert all(p.startswith("/api/v1") for p in paths)
    actual_ops = {(method, path) for path, ops in paths.items() for method in ops}
    expected_ops = {(method, path) for method, path, *_ in CATALOG}
    assert actual_ops == expected_ops


@pytest.mark.parametrize(
    ("method", "path", "success_status", "error_statuses", "is_stub", "has_idempotency_key"),
    CATALOG,
)
def test_catalog_operation_contract_us1_ac1_fr_002_fr_014_api_r15(
    method: str,
    path: str,
    success_status: int,
    error_statuses: tuple[int, ...],
    is_stub: bool,
    has_idempotency_key: bool,
) -> None:
    """US1-AC1, FR-002, FR-014, API-R15: Every catalog operation is published and typed."""
    paths = _openapi()["paths"]
    assert path in paths
    assert method in paths[path]
    operation = paths[path][method]
    responses = operation["responses"]

    success_key = str(success_status)
    assert success_key in responses
    if success_status == 204:
        assert "content" not in responses[success_key]
    else:
        schema = responses[success_key]["content"]["application/json"]["schema"]
        assert schema != {}
        assert schema.get("$ref", "").startswith("#/components/schemas/")

    for err_status in error_statuses:
        err_key = str(err_status)
        assert err_key in responses
        err_schema = responses[err_key]["content"]["application/json"]["schema"]
        assert err_schema == {"$ref": "#/components/schemas/ErrorEnvelope"}

    if is_stub:
        assert "501" in responses
        stub_schema = responses["501"]["content"]["application/json"]["schema"]
        assert stub_schema == {"$ref": "#/components/schemas/ErrorEnvelope"}

    if has_idempotency_key:
        params = operation.get("parameters", [])
        idem = [p for p in params if p.get("in") == "header" and p.get("name") == "Idempotency-Key"]
        assert len(idem) == 1
        assert idem[0].get("required") is False
