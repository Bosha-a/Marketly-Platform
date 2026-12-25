"""Unit tests for ContentService list, preview truncation, and signing (T010)."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.config import Settings
from app.schemas.brand_kits import Platform
from app.schemas.common import PageParams
from app.schemas.content import ContentFilters
from app.services import content as content_module
from app.services.content import ContentService

pytestmark = pytest.mark.anyio


def _settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="development",
        supabase_url="http://127.0.0.1:54321",  # type: ignore[arg-type]
        supabase_anon_key="anon-key",  # type: ignore[arg-type]
        supabase_service_role_key="service-role-key",  # type: ignore[arg-type]
        database_url="postgresql://postgres:postgres@127.0.0.1:54322/postgres",  # type: ignore[arg-type]
        cors_origins=["http://localhost:3000"],
    )


class _StubRepo:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows
        self.list_calls: list[tuple[ContentFilters, int, tuple[datetime, UUID] | None]] = []

    async def list(
        self,
        filters: ContentFilters,
        limit: int,
        after: tuple[datetime, UUID] | None = None,
    ) -> list[dict[str, Any]]:
        self.list_calls.append((filters, limit, after))
        return list(self.rows)


def _row(
    *,
    caption: str = "Hello",
    image_path: str | None = None,
    created_at: str = "2026-12-15T10:00:00Z",
) -> dict[str, Any]:
    return {
        "id": str(uuid4()),
        "platform": "instagram",
        "caption": caption,
        "image_path": image_path,
        "text_model": "fake-text-gemini",
        "image_model": "fake-image-gemini" if image_path else None,
        "is_favorite": False,
        "created_at": created_at,
        "kit_name": "Roastery",
    }


async def test_caption_preview_truncates_at_140_code_points_without_splitting_astral_chars(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    astral = "🔥" * 145
    row = _row(caption=astral)
    repo = _StubRepo([row])
    signing_calls: list[list[str]] = []

    async def fake_signed_urls(
        _settings: Settings, _bucket: str, paths: list[str], *, expires_in: int
    ) -> dict[str, tuple[str, int]]:
        _ = expires_in
        signing_calls.append(list(paths))
        return {}

    monkeypatch.setattr(content_module.signing, "signed_urls", fake_signed_urls)

    service = ContentService(repo, _settings())  # type: ignore[arg-type]
    page = await service.list(ContentFilters(), PageParams(limit=20))

    assert len(page.items) == 1
    preview = page.items[0].caption_preview
    assert preview == "🔥" * 140
    assert len(preview) == 140
    preview.encode("utf-8")  # Valid UTF-8 with no surrogate halves.
    assert signing_calls == []


async def test_list_batches_signing_and_handles_unsignable_path_gracefully(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uid = uuid4()
    valid_1 = f"{uid}/{uuid4()}/{uuid4()}.png"
    valid_2 = f"{uid}/{uuid4()}/{uuid4()}.png"
    unsignable = f"{uid}/{uuid4()}/missing.png"

    rows = [
        _row(caption="First", image_path=valid_1, created_at="2026-12-15T10:03:00Z"),
        _row(caption="Second", image_path=unsignable, created_at="2026-12-15T10:02:00Z"),
        _row(caption="Third", image_path=None, created_at="2026-12-15T10:01:00Z"),
        _row(
            caption="Extra row for next_cursor",
            image_path=valid_2,
            created_at="2026-12-15T10:00:00Z",
        ),
    ]
    repo = _StubRepo(rows)
    signing_calls: list[list[str]] = []

    async def fake_signed_urls(
        _settings: Settings, bucket: str, paths: list[str], *, expires_in: int
    ) -> dict[str, tuple[str, int]]:
        assert bucket == "generated-images"
        assert expires_in == 600
        signing_calls.append(list(paths))
        # Omit `unsignable` to simulate signing failure for that one path.
        return {valid_1: ("https://signed.test/1.png", 600)}

    monkeypatch.setattr(content_module.signing, "signed_urls", fake_signed_urls)

    service = ContentService(repo, _settings())  # type: ignore[arg-type]
    page = await service.list(ContentFilters(), PageParams(limit=3))

    assert len(page.items) == 3
    assert page.next_cursor is not None
    # Only the visible page's valid image paths are signed in one batched call.
    assert signing_calls == [[valid_1, unsignable]]
    assert page.items[0].thumbnail_url == "https://signed.test/1.png"
    assert page.items[1].thumbnail_url is None
    assert page.items[2].thumbnail_url is None


async def test_repo_filter_mapping_and_re_escape() -> None:
    from app.repositories.content import ContentRepo
    from tests.unit.test_content_repo import _FakeBuilder, _FakeUserDb

    builder = _FakeBuilder(response_data=[])
    db = _FakeUserDb(builder)
    repo = ContentRepo(db, uuid4())  # type: ignore[arg-type]

    kit_id = uuid4()
    t_from = datetime(2026, 12, 1, 0, 0, 0, tzinfo=UTC)
    t_to = datetime(2026, 12, 2, 0, 0, 0, tzinfo=UTC)
    filters = ContentFilters(
        platform=Platform.INSTAGRAM,
        brand_kit_id=kit_id,
        favorite=True,
        created_from=t_from,
        created_to=t_to,
        q="50% * a_b",
    )

    await repo.list(filters, 20)

    assert ("eq", ("platform", "instagram")) in builder.calls
    assert ("eq", ("brand_kit_snapshot->>id", str(kit_id))) in builder.calls
    assert ("eq", ("is_favorite", True)) in builder.calls
    assert ("gte", ("created_at", "2026-12-01T00:00:00Z")) in builder.calls
    assert ("lt", ("created_at", "2026-12-02T00:00:00Z")) in builder.calls
    assert ("filter", ("caption", "imatch", re.escape("50% * a_b"))) in builder.calls


def test_content_patch_exactly_one_action_and_trim() -> None:
    from pydantic import ValidationError

    from app.schemas.content import ContentPatch

    assert ContentPatch.model_validate({"caption": "  Hello  "}).caption == "Hello"
    assert ContentPatch.model_validate({"revert_caption": True}).revert_caption is True
    assert ContentPatch.model_validate({"is_favorite": False}).is_favorite is False

    for bad in (
        {},
        {"caption": "x", "revert_caption": True},
        {"caption": "x", "is_favorite": True},
        {"revert_caption": True, "is_favorite": True},
        {"revert_caption": False},
        {"caption": ""},
        {"caption": "   "},
    ):
        with pytest.raises(ValidationError):
            ContentPatch.model_validate(bad)


async def test_patch_enforces_platform_caption_limit_and_revert(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.domain.platforms import PLATFORMS
    from app.errors import ApiError
    from app.schemas.content import ContentPatch

    item_id = uuid4()
    gen_id = uuid4()

    class _PatchRepo:
        def __init__(self, platform: str = "instagram") -> None:
            self.platform = platform
            self.row: dict[str, Any] = {
                "id": str(item_id),
                "generation_id": str(gen_id),
                "source_content_id": None,
                "platform": platform,
                "caption": "Edited",
                "original_caption": "Original caption",
                "hashtags": ["#a"],
                "image_path": f"{uuid4()}/{gen_id}/{item_id}.png",
                "image_width": 1080,
                "image_height": 1350,
                "provider": "gemini",
                "text_model": "fake-text-gemini",
                "image_model": "fake-image-gemini",
                "brand_kit_snapshot": {
                    "id": str(uuid4()),
                    "name": "Kit",
                    "colors": [{"hex": "#112233", "role": "primary"}],
                    "fonts": {
                        "heading": {"family": "Inter", "fallback": "sans-serif"},
                        "body": {"family": "Inter", "fallback": "sans-serif"},
                    },
                    "logo_kinds": [],
                },
                "is_favorite": False,
                "created_at": "2026-12-15T23:30:00-05:00",
                "updated_at": "2026-12-15T23:30:00-05:00",
                "generations": {
                    "brand_kit_id": str(uuid4()),
                    "provider": "gemini",
                    "text_model": "fake-text-gemini",
                    "image_model": "fake-image-gemini",
                    "logo_overlay": None,
                    "status": "succeeded",
                    "output": "caption_and_image",
                },
                "version_group_id": str(item_id),
            }
            self.updated_fields: list[dict[str, Any]] = []
            self.reverted = False

        async def get(self, content_id: UUID) -> dict[str, Any] | None:
            assert content_id == item_id
            return dict(self.row)

        async def versions(self, version_group_id: UUID) -> list[dict[str, Any]]:
            assert str(version_group_id) == self.row["version_group_id"]
            return [
                {
                    "id": str(item_id),
                    "created_at": self.row["created_at"],
                    "source_content_id": None,
                }
            ]

        async def update(self, content_id: UUID, fields: dict[str, Any]) -> dict[str, Any] | None:
            assert content_id == item_id
            self.updated_fields.append(fields)
            self.row.update(fields)
            return dict(self.row)

        async def revert_caption(self, content_id: UUID) -> dict[str, Any] | None:
            assert content_id == item_id
            self.reverted = True
            self.row["caption"] = self.row["original_caption"]
            return dict(self.row)

    download_names: list[str | None] = []

    async def fake_signed_urls(
        _settings: Settings, _bucket: str, paths: list[str], *, expires_in: int
    ) -> dict[str, tuple[str, int]]:
        _ = expires_in
        return {p: ("https://signed.test/img.png", 600) for p in paths}

    async def fake_signed_url(
        _settings: Settings,
        _bucket: str,
        _path: str,
        *,
        expires_in: int,
        download: str | None = None,
    ) -> tuple[str, int]:
        _ = expires_in
        download_names.append(download)
        return (f"https://signed.test/dl.png?download={download}", 600)

    monkeypatch.setattr(content_module.signing, "signed_urls", fake_signed_urls)
    monkeypatch.setattr(content_module.signing, "signed_url", fake_signed_url)

    repo = _PatchRepo("instagram")
    service = ContentService(repo, _settings())  # type: ignore[arg-type]

    # Over platform limit -> 422
    limit = PLATFORMS[Platform.INSTAGRAM].caption_hard_limit
    with pytest.raises(ApiError) as exc_info:
        await service.patch(item_id, ContentPatch(caption="a" * (limit + 1)))
    assert exc_info.value.status == 422
    assert exc_info.value.code == "validation.failed"
    assert "caption" in exc_info.value.details["fields"]

    # Revert -> writes stored original_caption & formats UTC download name (2026-12-16)
    out = await service.patch(item_id, ContentPatch(revert_caption=True))
    assert repo.reverted is True
    assert out.caption == "Original caption"
    assert download_names[-1] == "marketly-instagram-2026-12-16.png"


async def test_list_degrades_to_null_thumbnails_when_signing_call_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uid = uuid4()
    row = _row(caption="Has image", image_path=f"{uid}/{uuid4()}/{uuid4()}.png")
    repo = _StubRepo([row])

    async def failing_signed_urls(
        _settings: Settings, _bucket: str, _paths: list[str], *, expires_in: int
    ) -> dict[str, tuple[str, int]]:
        _ = expires_in
        raise RuntimeError("storage unavailable")

    monkeypatch.setattr(content_module.signing, "signed_urls", failing_signed_urls)

    service = ContentService(repo, _settings())  # type: ignore[arg-type]
    page = await service.list(ContentFilters(), PageParams(limit=20))

    assert [item.caption_preview for item in page.items] == ["Has image"]
    assert page.items[0].thumbnail_url is None


def test_content_patch_refuses_caption_over_largest_platform_limit() -> None:
    from pydantic import ValidationError

    from app.schemas.content import CAPTION_MAX_LENGTH, ContentPatch

    assert ContentPatch(caption="x" * CAPTION_MAX_LENGTH).caption is not None
    with pytest.raises(ValidationError):
        ContentPatch(caption="x" * (CAPTION_MAX_LENGTH + 1))


@pytest.mark.parametrize(
    ("status", "output", "image_path", "kit_id", "expected_retry"),
    [
        ("partially_succeeded", "caption_and_image", None, str(uuid4()), True),
        ("partially_succeeded", "caption_and_image", "u/g/c.png", str(uuid4()), False),
        ("succeeded", "caption_and_image", None, str(uuid4()), False),
        ("partially_succeeded", "caption", None, None, False),
    ],
)
async def test_get_detail_populates_regeneration_defaults_and_versions(
    monkeypatch: pytest.MonkeyPatch,
    status: str,
    output: str,
    image_path: str | None,
    kit_id: str | None,
    expected_retry: bool,
) -> None:
    item_id = uuid4()
    root_id = uuid4()
    gen_id = uuid4()
    overlay = (
        {"logo": "primary", "position": "bottom_right"} if output == "caption_and_image" else None
    )

    class _DetailRepo:
        async def get(self, _cid: UUID) -> dict[str, Any] | None:
            return {
                "id": str(item_id),
                "generation_id": str(gen_id),
                "source_content_id": str(root_id),
                "version_group_id": str(root_id),
                "platform": "instagram",
                "caption": "Caption",
                "original_caption": "Original",
                "hashtags": [],
                "image_path": image_path,
                "image_width": 1080 if image_path else None,
                "image_height": 1350 if image_path else None,
                "provider": "gemini",
                "text_model": "fake-text-gemini",
                "image_model": "fake-image-gemini" if output == "caption_and_image" else None,
                "brand_kit_snapshot": {
                    "id": str(uuid4()),
                    "name": "Archived Kit",
                    "colors": [{"hex": "#112233", "role": "primary"}],
                    "fonts": {
                        "heading": {"family": "Inter", "fallback": "sans-serif"},
                        "body": {"family": "Inter", "fallback": "sans-serif"},
                    },
                    "logo_kinds": ["primary"] if overlay else [],
                },
                "is_favorite": False,
                "created_at": "2026-12-20T10:01:00Z",
                "updated_at": "2026-12-20T10:01:00Z",
                "generations": {
                    "brand_kit_id": kit_id,
                    "provider": "gemini",
                    "text_model": "fake-text-gemini",
                    "image_model": "fake-image-gemini" if output == "caption_and_image" else None,
                    "logo_overlay": overlay,
                    "status": status,
                    "output": output,
                },
            }

        async def versions(self, group_id: UUID) -> list[dict[str, Any]]:
            assert group_id == root_id
            return [
                {
                    "id": str(root_id),
                    "created_at": "2026-12-20T10:00:00Z",
                    "source_content_id": None,
                },
                {
                    "id": str(item_id),
                    "created_at": "2026-12-20T10:01:00Z",
                    "source_content_id": str(root_id),
                },
            ]

    async def fake_signed_urls(*_a: Any, **_kw: Any) -> dict[str, tuple[str, int]]:
        return {}

    monkeypatch.setattr(content_module.signing, "signed_urls", fake_signed_urls)

    service = ContentService(_DetailRepo(), _settings())  # type: ignore[arg-type]
    out = await service.get_detail(item_id)

    assert out.regeneration.brand_kit_id == (UUID(kit_id) if kit_id else None)
    assert out.regeneration.brand_kit_name == "Archived Kit"
    assert out.regeneration.image_retry_available is expected_retry
    assert [v.id for v in out.versions] == [root_id, item_id]
    assert [v.source_content_id for v in out.versions] == [None, root_id]


def _detail_row(*, hashtags: list[str], platform: str = "instagram") -> dict[str, Any]:
    item_id = uuid4()
    gen_id = uuid4()
    font = {"family": "Inter", "fallback": "sans-serif"}
    return {
        "id": str(item_id),
        "generation_id": str(gen_id),
        "source_content_id": None,
        "platform": platform,
        "caption": "Before",
        "original_caption": "Before",
        "hashtags": hashtags,
        "image_path": f"{uuid4()}/{gen_id}/{item_id}.png",
        "image_width": 1080,
        "image_height": 1350,
        "provider": "gemini",
        "text_model": "fake-text-gemini",
        "image_model": "fake-image-gemini",
        "brand_kit_snapshot": {
            "id": str(uuid4()),
            "name": "Kit",
            "colors": [{"hex": "#112233", "role": "primary"}],
            "fonts": {"heading": font, "body": font},
            "logo_kinds": [],
        },
        "is_favorite": False,
        "created_at": "2026-12-15T10:00:00Z",
        "updated_at": "2026-12-15T10:00:00Z",
        "generations": {"logo_overlay": None},
    }


class _RowRepo:
    """In-memory single-row repo that records cleanup reads."""

    def __init__(self, row: dict[str, Any]) -> None:
        self.row = row
        self.cleanup_reads = 0

    async def list(self, *_args: Any, **_kwargs: Any) -> list[dict[str, Any]]:
        return []

    async def get(self, _content_id: UUID) -> dict[str, Any]:
        return dict(self.row)

    async def update(self, _content_id: UUID, fields: dict[str, Any]) -> dict[str, Any]:
        self.row.update(fields)
        return dict(self.row)

    async def delete(self, _content_id: UUID) -> bool:
        return True

    async def versions(self, _group_id: UUID) -> list[dict[str, Any]]:
        return []

    async def pending_cleanup(self, limit: int = 20) -> list[str]:
        _ = limit
        self.cleanup_reads += 1
        return []


async def _storage_down(*_args: Any, **_kwargs: Any) -> Any:
    raise RuntimeError("storage unavailable")


async def test_patch_succeeds_without_links_when_signing_fails_but_detail_still_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.schemas.content import ContentPatch

    monkeypatch.setattr(content_module.signing, "signed_urls", _storage_down)
    repo = _RowRepo(_detail_row(hashtags=[]))
    service = ContentService(repo, _settings())  # type: ignore[arg-type]

    out = await service.patch(uuid4(), ContentPatch(is_favorite=True))

    assert out.is_favorite is True
    assert out.image_url is None
    assert out.download_url is None
    with pytest.raises(RuntimeError):
        await service.get_detail(uuid4())


@pytest.mark.parametrize(
    ("caption", "hashtags", "allowed"),
    [
        ("a" * 2200, [], True),
        ("a" * 2193, ["#tags"], True),  # 2193 + blank line (2) + "#tags" (5) = 2200
        ("a" * 2194, ["#tags"], False),
        ("🔥" * 1100, [], True),  # Two UTF-16 units each, as generation counts them.
        ("🔥" * 1101, [], False),
    ],
)
async def test_patch_counts_caption_with_hashtags_like_generation(
    monkeypatch: pytest.MonkeyPatch,
    caption: str,
    hashtags: list[str],
    allowed: bool,
) -> None:
    from app.errors import ApiError
    from app.schemas.content import ContentPatch

    monkeypatch.setattr(content_module.signing, "signed_urls", _storage_down)
    repo = _RowRepo(_detail_row(hashtags=hashtags))
    service = ContentService(repo, _settings())  # type: ignore[arg-type]

    if allowed:
        assert (await service.patch(uuid4(), ContentPatch(caption=caption))).caption == caption
        return
    with pytest.raises(ApiError) as exc_info:
        await service.patch(uuid4(), ContentPatch(caption=caption))
    assert exc_info.value.status == 422
    assert "2200" in exc_info.value.details["fields"]["caption"]
    assert repo.row["caption"] == "Before"


def test_blank_caption_error_is_reported_on_the_caption_field() -> None:
    from pydantic import ValidationError

    from app.schemas.content import ContentPatch

    with pytest.raises(ValidationError) as exc_info:
        ContentPatch.model_validate({"caption": "   "})
    error = exc_info.value.errors()[0]
    assert error["loc"] == ("caption",)
    assert "Caption cannot be blank." in error["msg"]


async def test_list_and_delete_do_not_wait_for_image_cleanup() -> None:
    class _Storage:
        async def upload(self, *_args: Any) -> None: ...

        async def remove(self, _paths: list[str]) -> None: ...

    repo = _RowRepo(_detail_row(hashtags=[]))
    service = ContentService(repo, _settings(), _Storage())  # type: ignore[arg-type]

    await service.list(ContentFilters(), PageParams(limit=20))
    await service.delete(uuid4())

    assert repo.cleanup_reads == 0


async def test_reused_image_reports_the_overlay_and_model_that_made_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(content_module.signing, "signed_urls", _storage_down)
    image_gen = uuid4()
    overlay = {"logo": "primary", "position": "top_left"}
    row = _detail_row(hashtags=[])
    # A caption-only version: its own generation has no image model or overlay.
    row["image_path"] = f"{uuid4()}/{image_gen}/{uuid4()}.png"
    row["generations"] = {
        "brand_kit_id": None,
        "provider": "gemini",
        "text_model": "fake-text-gemini",
        "image_model": None,
        "logo_overlay": None,
        "status": "succeeded",
        "output": "caption",
    }

    class _Repo(_RowRepo):
        async def logo_overlay_of(self, generation_id: UUID) -> dict[str, Any] | None:
            assert generation_id == image_gen
            return overlay

    service = ContentService(_Repo(row), _settings())  # type: ignore[arg-type]
    monkeypatch.setattr(content_module.signing, "is_valid_storage_path", lambda _path: False)
    out = await service.get_detail(uuid4())

    assert out.image_model == "fake-image-gemini"
    assert out.regeneration.image_model == "fake-image-gemini"
    assert out.logo_overlay is not None
    assert out.logo_overlay.model_dump(mode="json") == overlay
    assert out.regeneration.logo_overlay == out.logo_overlay
