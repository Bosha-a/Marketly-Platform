"""Unit tests for GET /api/v1/models (T012, PRV-AC3, PRV-R6)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.auth.deps import CurrentUser, get_current_user
from app.config import Settings
from app.main import create_app
from app.providers.catalog import ModelRegistry
from app.services.models import get_model_registry


def _make_settings(*, fake_providers: bool = False) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="development",
        supabase_url="http://127.0.0.1:54321",  # type: ignore[arg-type]
        supabase_anon_key="anon-key",  # type: ignore[arg-type]
        supabase_service_role_key="service-role-key",  # type: ignore[arg-type]
        database_url="postgresql://postgres:postgres@127.0.0.1:54322/postgres",  # type: ignore[arg-type]
        cors_origins=["http://localhost:3000"],
        fake_providers=fake_providers,
        git_sha="models-endpoint-test",
    )


def _fake_user() -> CurrentUser:
    return CurrentUser(
        id=uuid4(),
        email="user@example.com",
        access_token=SecretStr("test-token-value"),
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )


def _write_registry(tmp_path: Path, body: str) -> ModelRegistry:
    path = tmp_path / "models.toml"
    path.write_text(body.strip() + "\n", encoding="utf-8")
    return ModelRegistry.load(path, fake=True)


def test_models_requires_authentication() -> None:
    app = create_app(_make_settings(fake_providers=True))
    client = TestClient(app)
    response = client.get("/api/v1/models")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "auth.missing_token"


def test_disabled_model_not_listed(tmp_path: Path) -> None:
    registry = _write_registry(
        tmp_path,
        """
[[models]]
id = "fake-text-enabled"
provider = "gemini"
kind = "text"
display_name = "Enabled Gemini Text"
doc_url = "https://example.com/docs/1"
verified_at = 2026-12-01
enabled = true

[[models]]
id = "fake-text-disabled"
provider = "gemini"
kind = "text"
display_name = "Disabled Gemini Text"
enabled = false
""",
    )
    app = create_app(_make_settings())
    app.dependency_overrides[get_current_user] = _fake_user
    app.dependency_overrides[get_model_registry] = lambda: registry

    client = TestClient(app)
    response = client.get("/api/v1/models")

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "private, max-age=300"
    payload = response.json()
    gemini_text = payload["providers"]["gemini"]["text"]
    assert [m["id"] for m in gemini_text] == ["fake-text-enabled"]
    for forbidden_key in ("doc_url", "verified_at", "enabled"):
        assert forbidden_key not in gemini_text[0]


def test_models_grouped_by_provider_and_kind(tmp_path: Path) -> None:
    registry = _write_registry(
        tmp_path,
        """
[[models]]
id = "fake-zeta"
provider = "gemini"
kind = "text"
display_name = "Zeta Text"
doc_url = "https://example.com/docs/z"
verified_at = 2026-12-01
enabled = true

[[models]]
id = "fake-alpha"
provider = "gemini"
kind = "text"
display_name = "Alpha Text"
doc_url = "https://example.com/docs/a"
verified_at = 2026-12-01
enabled = true

[[models]]
id = "fake-img-disabled"
provider = "gemini"
kind = "image"
display_name = "Disabled Image"
aspect_ratios = ["1:1"]
enabled = false

[[models]]
id = "fake-openai-img"
provider = "openai"
kind = "image"
display_name = "OpenAI Image"
aspect_ratios = ["1:1", "4:5", "1.91:1"]
doc_url = "https://example.com/docs/oi"
verified_at = 2026-12-01
enabled = true
""",
    )
    app = create_app(_make_settings())
    app.dependency_overrides[get_current_user] = _fake_user
    app.dependency_overrides[get_model_registry] = lambda: registry

    client = TestClient(app)
    response = client.get("/api/v1/models?unknown_param=ignored")

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "private, max-age=300"
    assert response.json() == {
        "providers": {
            "gemini": {
                "text": [
                    {
                        "id": "fake-alpha",
                        "provider": "gemini",
                        "kind": "text",
                        "display_name": "Alpha Text",
                        "aspect_ratios": [],
                    },
                    {
                        "id": "fake-zeta",
                        "provider": "gemini",
                        "kind": "text",
                        "display_name": "Zeta Text",
                        "aspect_ratios": [],
                    },
                ]
            },
            "openai": {
                "image": [
                    {
                        "id": "fake-openai-img",
                        "provider": "openai",
                        "kind": "image",
                        "display_name": "OpenAI Image",
                        "aspect_ratios": ["1:1", "4:5", "1.91:1"],
                    }
                ]
            },
        }
    }


def test_models_with_fake_providers_returns_four_fake_models() -> None:
    app = create_app(_make_settings(fake_providers=True))
    app.dependency_overrides[get_current_user] = _fake_user

    client = TestClient(app)
    response = client.get("/api/v1/models")

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "private, max-age=300"
    providers = response.json()["providers"]
    assert providers["gemini"]["text"][0]["id"] == "fake-text-gemini"
    assert providers["gemini"]["image"][0]["id"] == "fake-image-gemini"
    assert providers["openai"]["text"][0]["id"] == "fake-text-openai"
    assert providers["openai"]["image"][0]["id"] == "fake-image-openai"
