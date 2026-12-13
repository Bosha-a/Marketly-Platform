"""The logo PUT checks ownership before it reads the multipart body."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.auth.deps import CurrentUser, get_current_user
from app.config import Settings
from app.errors import not_found
from app.main import create_app
from app.services.brand_kits import get_brand_kit_service


def _settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="development",
        supabase_url="http://127.0.0.1:54321",  # type: ignore[arg-type]
        supabase_anon_key="anon-key",  # type: ignore[arg-type]
        supabase_service_role_key="service-role-key",  # type: ignore[arg-type]
        database_url="postgresql://postgres:postgres@127.0.0.1:54322/postgres",  # type: ignore[arg-type]
        cors_origins=["http://localhost:3000"],
        git_sha="logo-route-test",
    )


def _user() -> CurrentUser:
    return CurrentUser(
        id=uuid4(),
        email="user@example.com",
        access_token=SecretStr("token"),
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )


class _FakeService:
    def __init__(self, *, owns: bool) -> None:
        self.owns = owns
        self.put_calls = 0

    async def require_kit(self, kit_id: UUID) -> None:
        if not self.owns:
            raise not_found("brand_kit")

    async def put_logo(self, kit_id: UUID, kind: Any, upload: Any) -> Any:
        self.put_calls += 1
        raise AssertionError("not reached in these tests")


def _client(service: _FakeService) -> TestClient:
    app = create_app(_settings())
    app.dependency_overrides[get_current_user] = _user
    app.dependency_overrides[get_brand_kit_service] = lambda: service
    return TestClient(app)


def test_unowned_kit_is_404_before_the_body_is_parsed() -> None:
    """A malformed multipart body would be a 400 if it were parsed first."""
    resp = _client(_FakeService(owns=False)).put(
        f"/api/v1/brand-kits/{uuid4()}/logos/primary",
        headers={"Content-Type": "multipart/form-data; boundary=x"},
        content=b"--x\r\nthis is not multipart",
    )
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "brand_kit.not_found"


def test_missing_file_part_is_422_on_the_file_field() -> None:
    service = _FakeService(owns=True)
    resp = _client(service).put(
        f"/api/v1/brand-kits/{uuid4()}/logos/primary",
        files={"other": ("a.png", b"x", "image/png")},
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["details"]["fields"] == {"file": "Field required"}
    assert service.put_calls == 0


def test_file_part_sent_as_text_is_422_on_the_file_field() -> None:
    service = _FakeService(owns=True)
    resp = _client(service).put(
        f"/api/v1/brand-kits/{uuid4()}/logos/primary", data={"file": "not a file"}
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "validation.failed"
    assert resp.json()["error"]["details"]["fields"] == {"file": "Field required"}
    assert service.put_calls == 0


def test_two_files_are_still_refused() -> None:
    resp = _client(_FakeService(owns=True)).put(
        f"/api/v1/brand-kits/{uuid4()}/logos/primary",
        files=[("file", ("a.png", b"x", "image/png")), ("file", ("b.png", b"y", "image/png"))],
    )
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "request.malformed"


def test_no_body_is_422_on_the_file_field() -> None:
    resp = _client(_FakeService(owns=True)).put(f"/api/v1/brand-kits/{uuid4()}/logos/primary")
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "validation.failed"
    assert resp.json()["error"]["details"]["fields"] == {"file": "Field required"}


def test_openapi_still_documents_the_multipart_file_body() -> None:
    spec = create_app(_settings()).openapi()
    body = spec["paths"]["/api/v1/brand-kits/{brand_kit_id}/logos/{logo_kind}"]["put"][
        "requestBody"
    ]
    schema = body["content"]["multipart/form-data"]["schema"]
    assert body["required"] is True
    assert schema["required"] == ["file"]
    assert schema["properties"]["file"]["format"] == "binary"
