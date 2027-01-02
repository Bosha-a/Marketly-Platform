from __future__ import annotations

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def _make_settings(environment: str = "development", git_sha: str = "deadbeef") -> Settings:
    return Settings(
        _env_file=None,
        environment=environment,  # type: ignore[arg-type]
        supabase_url="http://127.0.0.1:54321",
        supabase_anon_key="anon-key",
        supabase_service_role_key="service-role-key",
        database_url="postgresql://postgres:postgres@127.0.0.1:54322/postgres",
        cors_origins="http://localhost:3000"
        if environment == "development"
        else "https://app.marketly.example",
        git_sha=git_sha,
    )


def test_health_returns_status_ok_and_commit() -> None:
    """GET /api/v1/health returns status ok and configured GIT_SHA."""
    app = create_app(_make_settings(git_sha="abc1234"))
    client = TestClient(app)

    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "commit": "abc1234"}


def test_docs_enabled_only_in_development() -> None:
    dev_app = create_app(_make_settings(environment="development"))
    assert dev_app.openapi_url == "/api/v1/openapi.json"
    assert dev_app.docs_url == "/api/v1/docs"

    for environment in ("staging", "production"):
        client = TestClient(create_app(_make_settings(environment=environment)))
        assert client.get("/api/v1/docs").status_code == 404
        assert client.get("/api/v1/openapi.json").status_code == 404
