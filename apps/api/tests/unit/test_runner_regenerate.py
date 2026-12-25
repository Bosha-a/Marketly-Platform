"""Unit tests for scope-aware run_generation and source-deleted error handling (T012)."""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

import pytest
from PIL import Image
from postgrest.exceptions import APIError as PostgrestAPIError
from pydantic import SecretStr

from app.errors import CONTENT_SOURCE_DELETED, PROVIDER_CONTENT_BLOCKED
from app.generation.runner import run_generation
from app.providers.base import CaptionResult, ImageResult
from app.providers.errors import ProviderError

pytestmark = pytest.mark.anyio

_USER_ID = UUID("11111111-1111-4111-8111-111111111111")
_GEN_ID = UUID("22222222-2222-4222-8222-222222222222")
_SOURCE_ID = UUID("33333333-3333-4333-8333-333333333333")
_KIT_ID = UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (100, 100), (20, 40, 60, 255)).save(buf, format="PNG")
    return buf.getvalue()


_PNG = _png_bytes()


def _source_item() -> dict[str, Any]:
    return {
        "id": str(_SOURCE_ID),
        "user_id": str(_USER_ID),
        "caption": "Edited source caption",
        "original_caption": "Original source caption",
        "hashtags": ["#coffee", "#morning"],
        "image_path": f"{_USER_ID}/old-gen/{_SOURCE_ID}.png",
        "image_width": 1080,
        "image_height": 1350,
    }


def _gen_row(
    *,
    scope: str | None,
    source_content_id: UUID | None = _SOURCE_ID,
    output: str | None = None,
) -> dict[str, Any]:
    effective_output = output or ("caption" if scope == "caption" else "caption_and_image")
    return {
        "id": str(_GEN_ID),
        "user_id": str(_USER_ID),
        "brand_kit_id": str(_KIT_ID),
        "brand_kit_snapshot": {
            "id": str(_KIT_ID),
            "name": "Roastery",
            "colors": [{"hex": "#112233", "role": "primary"}],
            "fonts": {
                "heading": {"family": "Inter", "fallback": "sans-serif"},
                "body": {"family": "Inter", "fallback": "sans-serif"},
            },
            "logos": [],
        },
        "platform": "instagram",
        "provider": "gemini",
        "text_model": "fake-text-gemini",
        "image_model": None if effective_output == "caption" else "fake-image-gemini",
        "brief": "Promote our new autumn roast to local regulars.",
        "goal": "promotion",
        "call_to_action": "Order now",
        "include_hashtags": True,
        "output": effective_output,
        "logo_overlay": None,
        "prompt_version": "v1",
        "source_content_id": str(source_content_id) if (scope and source_content_id) else None,
        "regenerate_scope": scope,
    }


@dataclass
class _FakeAdapter:
    caption_calls: int = 0
    image_calls: int = 0
    image_error: ProviderError | None = None

    async def generate_caption(self, *_args: Any, **_kwargs: Any) -> CaptionResult:
        self.caption_calls += 1
        return CaptionResult(text='{"caption": "New regenerated caption", "hashtags": ["fresh"]}')

    async def generate_image(self, *_args: Any, **_kwargs: Any) -> ImageResult:
        self.image_calls += 1
        if self.image_error is not None:
            raise self.image_error
        return ImageResult(data=_PNG, mime_type="image/png")


@dataclass
class _FakeRepo:
    source: dict[str, Any] | None
    finish_exc: Exception | None = None
    stages: list[str] = field(default_factory=list)
    finishes: list[tuple[str, dict[str, Any] | None, dict[str, Any] | None]] = field(
        default_factory=list
    )
    source_calls: int = 0

    async def source_for(self, content_id: UUID) -> dict[str, Any] | None:
        assert content_id == _SOURCE_ID
        self.source_calls += 1
        return self.source

    async def is_canceled(self, _gen_id: UUID) -> bool:
        return False

    async def mark_running(self, _gen_id: UUID, stage: str) -> bool:
        self.stages.append(stage)
        return True

    async def finish(
        self,
        _gen_id: UUID,
        status: str,
        error: dict[str, Any] | None,
        content: dict[str, Any] | None,
    ) -> bool:
        if self.finish_exc is not None and status != "failed":
            exc = self.finish_exc
            self.finish_exc = None
            raise exc
        self.finishes.append((status, error, content))
        return True

    async def content_exists(self, _content_id: UUID) -> bool:
        return False


@dataclass
class _FakeStorage:
    uploaded: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)

    async def upload(self, path: str, _data: bytes, _content_type: str) -> None:
        self.uploaded.append(path)

    async def remove(self, paths: list[str]) -> None:
        self.removed.extend(paths)


@dataclass
class _FakeCreds:
    async def mark_invalid(self, *_args: Any, **_kwargs: Any) -> None:
        return None


async def test_caption_scope_skips_image_and_copies_source_image_fields() -> None:
    src = _source_item()
    adapter = _FakeAdapter()
    repo = _FakeRepo(source=src)
    storage = _FakeStorage()

    await run_generation(
        _gen_row(scope="caption"),
        api_key=SecretStr("fake-key"),
        key_revision=uuid4(),
        adapter=adapter,  # type: ignore[arg-type]
        repo=repo,  # type: ignore[arg-type]
        storage=storage,
        credentials=_FakeCreds(),
    )

    assert adapter.caption_calls == 1
    assert adapter.image_calls == 0
    assert repo.stages == ["caption", "saving"]
    assert storage.uploaded == []
    assert storage.removed == []
    assert len(repo.finishes) == 1
    status, error, content = repo.finishes[0]
    assert status == "succeeded"
    assert error is None
    assert content is not None
    assert content["source_content_id"] == str(_SOURCE_ID)
    assert content["image_path"] == src["image_path"]
    assert content["image_width"] == 1080
    assert content["image_height"] == 1350
    assert content["original_caption"] == content["caption"]
    assert "New regenerated caption" in content["caption"]


async def test_image_scope_skips_caption_and_copies_source_caption_fields() -> None:
    src = _source_item()
    adapter = _FakeAdapter()
    repo = _FakeRepo(source=src)
    storage = _FakeStorage()

    await run_generation(
        _gen_row(scope="image"),
        api_key=SecretStr("fake-key"),
        key_revision=uuid4(),
        adapter=adapter,  # type: ignore[arg-type]
        repo=repo,  # type: ignore[arg-type]
        storage=storage,
        credentials=_FakeCreds(),
    )

    assert adapter.caption_calls == 0
    assert adapter.image_calls == 1
    assert "caption" not in repo.stages
    assert repo.stages == ["image", "saving"]
    assert len(storage.uploaded) == 1
    assert storage.removed == []
    status, error, content = repo.finishes[0]
    assert status == "succeeded"
    assert error is None
    assert content is not None
    assert content["source_content_id"] == str(_SOURCE_ID)
    assert content["caption"] == "Edited source caption"
    assert content["original_caption"] == "Original source caption"
    assert content["hashtags"] == ["#coffee", "#morning"]
    assert content["image_path"] == storage.uploaded[0]


async def test_image_scope_image_failure_ends_failed_with_no_content() -> None:
    adapter = _FakeAdapter(image_error=ProviderError(PROVIDER_CONTENT_BLOCKED, detail="blocked"))
    repo = _FakeRepo(source=_source_item())
    storage = _FakeStorage()

    await run_generation(
        _gen_row(scope="image"),
        api_key=SecretStr("fake-key"),
        key_revision=uuid4(),
        adapter=adapter,  # type: ignore[arg-type]
        repo=repo,  # type: ignore[arg-type]
        storage=storage,
        credentials=_FakeCreds(),
    )

    assert adapter.caption_calls == 0
    assert adapter.image_calls == 1
    assert storage.uploaded == []
    assert len(repo.finishes) == 1
    status, error, content = repo.finishes[0]
    assert status == "failed"
    assert error is not None
    assert error["code"] == PROVIDER_CONTENT_BLOCKED
    assert content is None


async def test_both_scope_keeps_010_behavior_and_partial_success() -> None:
    adapter = _FakeAdapter(image_error=ProviderError(PROVIDER_CONTENT_BLOCKED, detail="blocked"))
    repo = _FakeRepo(source=_source_item())
    storage = _FakeStorage()

    await run_generation(
        _gen_row(scope="both"),
        api_key=SecretStr("fake-key"),
        key_revision=uuid4(),
        adapter=adapter,  # type: ignore[arg-type]
        repo=repo,  # type: ignore[arg-type]
        storage=storage,
        credentials=_FakeCreds(),
    )

    assert adapter.caption_calls == 1
    assert adapter.image_calls == 1
    status, error, content = repo.finishes[0]
    assert status == "partially_succeeded"
    assert error is not None
    assert content is not None
    assert content["source_content_id"] == str(_SOURCE_ID)
    assert content["image_path"] is None


async def test_normal_generation_never_loads_source() -> None:
    adapter = _FakeAdapter()
    repo = _FakeRepo(source=None)
    storage = _FakeStorage()

    await run_generation(
        _gen_row(scope=None, source_content_id=None, output="caption"),
        api_key=SecretStr("fake-key"),
        key_revision=uuid4(),
        adapter=adapter,  # type: ignore[arg-type]
        repo=repo,  # type: ignore[arg-type]
        storage=storage,
        credentials=_FakeCreds(),
    )

    assert repo.source_calls == 0
    status, _error, content = repo.finishes[0]
    assert status == "succeeded"
    assert content is not None
    assert content["source_content_id"] is None


async def test_missing_source_at_start_finishes_source_deleted_without_provider_calls() -> None:
    adapter = _FakeAdapter()
    repo = _FakeRepo(source=None)
    storage = _FakeStorage()

    await run_generation(
        _gen_row(scope="caption"),
        api_key=SecretStr("fake-key"),
        key_revision=uuid4(),
        adapter=adapter,  # type: ignore[arg-type]
        repo=repo,  # type: ignore[arg-type]
        storage=storage,
        credentials=_FakeCreds(),
    )

    assert adapter.caption_calls == 0
    assert adapter.image_calls == 0
    assert len(repo.finishes) == 1
    status, error, content = repo.finishes[0]
    assert status == "failed"
    assert error is not None
    assert error["code"] == CONTENT_SOURCE_DELETED
    assert content is None


@pytest.mark.parametrize(
    ("scope", "pg_code", "pg_message", "expect_removed"),
    [
        (
            "caption",
            "P0001",
            "generated image path u/g/c.png is retired and cannot be attached",
            False,
        ),
        (
            "caption",
            "23503",
            "violates foreign key constraint content_items_source_content_user_fkey",
            False,
        ),
        (
            "image",
            "23503",
            "violates foreign key constraint content_items_source_content_user_fkey",
            True,
        ),
        (
            "both",
            "23503",
            "violates foreign key constraint content_items_source_content_user_fkey",
            True,
        ),
    ],
)
async def test_source_deleted_errors_at_finish_map_cleanly_and_clean_only_uploaded_image(
    scope: str,
    pg_code: str,
    pg_message: str,
    expect_removed: bool,
) -> None:
    adapter = _FakeAdapter()
    repo = _FakeRepo(
        source=_source_item(),
        finish_exc=PostgrestAPIError({"code": pg_code, "message": pg_message}),
    )
    storage = _FakeStorage()

    await run_generation(
        _gen_row(scope=scope),
        api_key=SecretStr("fake-key"),
        key_revision=uuid4(),
        adapter=adapter,  # type: ignore[arg-type]
        repo=repo,  # type: ignore[arg-type]
        storage=storage,
        credentials=_FakeCreds(),
    )

    if expect_removed:
        assert len(storage.uploaded) == 1
        assert storage.removed == storage.uploaded
    else:
        assert storage.uploaded == []
        assert storage.removed == []

    assert len(repo.finishes) == 1
    status, error, content = repo.finishes[0]
    assert status == "failed"
    assert error is not None
    assert error["code"] == CONTENT_SOURCE_DELETED
    assert content is None


async def test_image_scope_saves_caption_edits_made_while_the_image_was_generated() -> None:
    repo = _FakeRepo(source=_source_item())

    class _EditingAdapter(_FakeAdapter):
        async def generate_image(self, *args: Any, **kwargs: Any) -> ImageResult:
            assert repo.source is not None
            repo.source = {**repo.source, "caption": "Typo fixed"}
            return await super().generate_image(*args, **kwargs)

    await run_generation(
        _gen_row(scope="image"),
        api_key=SecretStr("fake-key"),
        key_revision=uuid4(),
        adapter=_EditingAdapter(),  # type: ignore[arg-type]
        repo=repo,  # type: ignore[arg-type]
        storage=_FakeStorage(),
        credentials=_FakeCreds(),
    )

    _status, _error, content = repo.finishes[0]
    assert content is not None
    assert content["caption"] == "Typo fixed"
    assert content["original_caption"] == "Original source caption"


async def test_image_scope_source_deleted_during_image_call_uploads_nothing() -> None:
    repo = _FakeRepo(source=_source_item())
    storage = _FakeStorage()

    class _DeletingAdapter(_FakeAdapter):
        async def generate_image(self, *args: Any, **kwargs: Any) -> ImageResult:
            repo.source = None
            return await super().generate_image(*args, **kwargs)

    await run_generation(
        _gen_row(scope="image"),
        api_key=SecretStr("fake-key"),
        key_revision=uuid4(),
        adapter=_DeletingAdapter(),  # type: ignore[arg-type]
        repo=repo,  # type: ignore[arg-type]
        storage=storage,
        credentials=_FakeCreds(),
    )

    status, error, content = repo.finishes[0]
    assert status == "failed"
    assert error is not None
    assert error["code"] == CONTENT_SOURCE_DELETED
    assert content is None
    assert storage.uploaded == []
