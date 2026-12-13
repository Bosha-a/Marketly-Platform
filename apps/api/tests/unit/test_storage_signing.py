"""Unit tests for the service-role storage gateway app.storage.signing (T005)."""

from __future__ import annotations

import builtins
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest

from app.config import Settings
from app.storage import signing

pytestmark = pytest.mark.anyio


def _make_settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="development",
        supabase_url="http://127.0.0.1:54321",  # type: ignore[arg-type]
        supabase_anon_key="anon-key",  # type: ignore[arg-type]
        supabase_service_role_key="service-role-key",  # type: ignore[arg-type]
        database_url="postgresql://postgres:postgres@127.0.0.1:54322/postgres",  # type: ignore[arg-type]
        cors_origins=["http://localhost:3000"],
        git_sha="storage-signing-test",
    )


class _FakeSession:
    def __init__(self) -> None:
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True


class _FakeBucket:
    def __init__(self, files: list[str] | None = None) -> None:
        self.files = list(files or [])
        self.uploads: list[tuple[str, bytes, dict[str, Any]]] = []
        self.removed: list[list[str]] = []
        self.listed: list[tuple[str | None, dict[str, Any] | None]] = []

    async def upload(
        self,
        path: str,
        data: bytes,
        file_options: dict[str, Any] | None = None,
    ) -> dict[str, str]:
        self.uploads.append((path, data, dict(file_options or {})))
        return {"Key": path}

    async def remove(self, paths: list[str]) -> list[dict[str, Any]]:
        self.removed.append(list(paths))
        names = {p.rsplit("/", 1)[1] for p in paths}
        self.files = [f for f in self.files if f not in names]
        return [{"name": p} for p in paths]

    async def list(
        self,
        path: str | None = None,
        options: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        self.listed.append((path, options))
        limit = int((options or {}).get("limit", 100))
        offset = int((options or {}).get("offset", 0))
        page = self.files[offset : offset + limit]
        items: list[dict[str, Any]] = [{"id": "obj", "name": name} for name in page]
        if offset == 0:
            items.append({"id": None, "name": "nested-subdir"})
        return items

    async def create_signed_url(self, path: str, expires_in: int) -> dict[str, str]:
        return {"signedURL": f"https://storage.test/sign/{path}?exp={expires_in}"}

    async def create_signed_urls(
        self,
        paths: builtins.list[str],
        expires_in: int,
    ) -> builtins.list[dict[str, Any]]:
        return [
            {
                "error": None,
                "path": p,
                "signedURL": f"https://storage.test/sign/{p}?exp={expires_in}",
            }
            for p in paths
        ]


class _FakeStorageClient:
    def __init__(self, bucket: _FakeBucket) -> None:
        self.bucket = bucket
        self.session = _FakeSession()

    def from_(self, bucket_id: str) -> _FakeBucket:
        self.bucket_id = bucket_id
        return self.bucket


@pytest.mark.parametrize(
    "bad_path",
    [
        "",
        "not-a-uuid/brand-kits/kit/logo.png",
        f"{uuid4()}/../other/logo.png",
        f"{uuid4()}/brand-kits/./logo.png",
        f"{uuid4()}/brand-kits/..",
        f"{uuid4()}\\brand-kits\\logo.png",
        f"/{uuid4()}/brand-kits/logo.png",
        f"{uuid4()}/brand-kits//logo.png",
        f"{uuid4()}/brand-kits/",
        f"{uuid4()}",
    ],
)
async def test_path_validation_refuses_unsafe_paths(
    monkeypatch: pytest.MonkeyPatch,
    bad_path: str,
) -> None:
    fake_client = _FakeStorageClient(_FakeBucket())
    monkeypatch.setattr(signing, "get_service_client", lambda _s: fake_client)
    settings = _make_settings()

    with pytest.raises(ValueError):
        await signing.upload_object(settings, "brand-assets", bad_path, b"png", "image/png")

    with pytest.raises(ValueError):
        await signing.remove_objects(settings, "brand-assets", [bad_path])

    with pytest.raises(ValueError):
        await signing.signed_url(settings, "brand-assets", bad_path)

    with pytest.raises(ValueError):
        await signing.signed_urls(settings, "brand-assets", [bad_path])

    assert fake_client.bucket.uploads == []
    assert fake_client.bucket.removed == []


async def test_upload_object_sends_x_upsert_false_and_closes_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bucket = _FakeBucket()
    fake_client = _FakeStorageClient(bucket)
    monkeypatch.setattr(signing, "get_service_client", lambda _s: fake_client)

    path = f"{uuid4()}/brand-kits/{uuid4()}/{uuid4()}.png"
    await signing.upload_object(_make_settings(), "brand-assets", path, b"img-bytes", "image/png")

    assert len(bucket.uploads) == 1
    up_path, up_data, opts = bucket.uploads[0]
    assert up_path == path
    assert up_data == b"img-bytes"
    assert opts["x-upsert"] == "false"
    assert opts["content-type"] == "image/png"
    assert fake_client.session.closed is True


async def test_signed_url_and_signed_urls_compute_expires_at(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixed_now = datetime(2026, 12, 13, 12, 0, 0, tzinfo=UTC)
    bucket = _FakeBucket()
    fake_client = _FakeStorageClient(bucket)
    monkeypatch.setattr(signing, "get_service_client", lambda _s: fake_client)
    monkeypatch.setattr(signing, "_utcnow", lambda: fixed_now)

    p1 = f"{uuid4()}/brand-kits/{uuid4()}/a.png"
    p2 = f"{uuid4()}/brand-kits/{uuid4()}/b.webp"

    url, exp = await signing.signed_url(_make_settings(), "brand-assets", p1, expires_in=600)
    assert url == f"https://storage.test/sign/{p1}?exp=600"
    assert exp == fixed_now + timedelta(seconds=600)
    assert fake_client.session.closed is True

    fake_client2 = _FakeStorageClient(_FakeBucket())
    monkeypatch.setattr(signing, "get_service_client", lambda _s: fake_client2)
    urls = await signing.signed_urls(_make_settings(), "brand-assets", [p1, p2], expires_in=300)
    assert urls == {
        p1: (f"https://storage.test/sign/{p1}?exp=300", fixed_now + timedelta(seconds=300)),
        p2: (f"https://storage.test/sign/{p2}?exp=300", fixed_now + timedelta(seconds=300)),
    }
    assert fake_client2.session.closed is True


async def test_clear_folder_pages_and_removes_direct_files_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bucket = _FakeBucket(files=[f"logo-{i}.png" for i in range(150)])
    fake_client = _FakeStorageClient(bucket)
    monkeypatch.setattr(signing, "get_service_client", lambda _s: fake_client)

    folder = f"{uuid4()}/brand-kits/{uuid4()}"
    await signing.clear_folder(_make_settings(), "brand-assets", folder)

    assert bucket.files == []
    removed_paths = [p for batch in bucket.removed for p in batch]
    assert len(removed_paths) == 150
    assert all(p.startswith(f"{folder}/") for p in removed_paths)
    assert all("nested-subdir" not in p for p in removed_paths)
    assert fake_client.session.closed is True


def test_dots_inside_a_file_name_are_not_traversal() -> None:
    assert signing.is_valid_storage_path(f"{uuid4()}/brand-kits/{uuid4()}/logo..png")
    assert not signing.is_valid_storage_path(f"{uuid4()}/brand-kits/../logo.png")


async def test_signed_urls_leaves_out_a_path_storage_cannot_sign(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    good = f"{uuid4()}/brand-kits/{uuid4()}/a.png"
    missing = f"{uuid4()}/brand-kits/{uuid4()}/gone.png"

    class _PartlyFailingBucket(_FakeBucket):
        async def create_signed_urls(
            self, paths: builtins.list[str], expires_in: int
        ) -> builtins.list[dict[str, Any]]:
            return [
                {"error": None, "path": good, "signedURL": "https://storage.test/a"},
                {"error": "Object not found", "path": missing, "signedURL": None},
            ]

    monkeypatch.setattr(
        signing, "get_service_client", lambda _s: _FakeStorageClient(_PartlyFailingBucket())
    )
    urls = await signing.signed_urls(_make_settings(), "brand-assets", [good, missing])
    assert list(urls) == [good]
