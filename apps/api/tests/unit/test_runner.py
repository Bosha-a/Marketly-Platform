"""Unit tests for run_generation with an in-memory GenerationRepo fake (T021)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr

from app.generation.runner import run_generation
from app.images.output import GeneratedImage, normalize_generated
from app.providers.base import CaptionRequest, ImageRequest
from app.providers.errors import PROVIDER_MESSAGES, ProviderError
from app.providers.fake import FakeAdapter
from app.schemas.credentials import Provider

pytestmark = pytest.mark.anyio


@dataclass
class InMemoryGenerationRepo:
    """In-memory GenerationRepo fake recording every stage and finish call."""

    row: dict[str, Any]
    stages: list[tuple[str, str | None]] = field(default_factory=list)
    finish_calls: list[tuple[str, dict[str, Any] | None, dict[str, Any] | None]] = field(
        default_factory=list
    )
    canceled: bool = False
    finish_result: bool = True

    async def mark_running(self, generation_id: UUID, stage: str) -> bool:
        assert str(generation_id) == str(self.row["id"])
        if self.canceled:
            return False
        self.row["status"] = "running"
        self.row["stage"] = stage
        self.stages.append(("running", stage))
        return True

    async def finish(
        self,
        generation_id: UUID,
        status: str,
        error: dict[str, Any] | None,
        content: dict[str, Any] | None,
    ) -> bool:
        assert str(generation_id) == str(self.row["id"])
        self.finish_calls.append((status, error, content))
        if not self.finish_result or self.canceled:
            return False
        self.row["status"] = status
        self.row["stage"] = None
        self.row["error"] = error
        self.stages.append((status, None))
        return True

    async def is_canceled(self, generation_id: UUID) -> bool:
        assert str(generation_id) == str(self.row["id"])
        return self.canceled

    async def content_exists(self, content_id: UUID) -> bool:
        return any(
            content is not None and content["id"] == str(content_id)
            for status, _, content in self.finish_calls
            if self.row["status"] == status
        )


@dataclass
class FakeStorage:
    uploads: list[tuple[str, bytes, str]] = field(default_factory=list)
    removals: list[list[str]] = field(default_factory=list)

    async def upload(self, path: str, data: bytes, content_type: str) -> None:
        self.uploads.append((path, data, content_type))

    async def remove(self, paths: list[str]) -> None:
        self.removals.append(list(paths))


class FakeCredentials:
    def __init__(self) -> None:
        self.invalidated: list[tuple[UUID, Provider, UUID]] = []

    async def mark_invalid(
        self,
        user_id: UUID,
        provider: Provider,
        revision: UUID,
        checked_at: Any = None,
    ) -> None:
        _ = checked_at
        self.invalidated.append((user_id, provider, revision))


def _sample_gen(user_id: UUID) -> dict[str, Any]:
    return {
        "id": str(uuid4()),
        "user_id": str(user_id),
        "platform": "instagram",
        "provider": "gemini",
        "text_model": "fake-gemini-text",
        "image_model": "fake-gemini-image",
        "brief": "Launch our seasonal iced latte with oat milk.",
        "goal": "promotion",
        "call_to_action": "Try it today",
        "include_hashtags": True,
        "output": "caption_and_image",
        "prompt_version": "v1",
        "brand_kit_snapshot": {
            "id": str(uuid4()),
            "name": "Cafe Kit",
            "colors": [{"hex": "#112233", "role": "primary"}],
            "fonts": {
                "heading": {"family": "Inter", "fallback": "sans-serif"},
                "body": {"family": "Inter", "fallback": "sans-serif"},
            },
            "logos": [],
        },
        "status": "queued",
        "stage": None,
    }


async def test_run_generation_happy_path_stage_order_and_pipeline() -> None:
    user_id = uuid4()
    gen = _sample_gen(user_id)
    repo = InMemoryGenerationRepo(gen)
    storage = FakeStorage()
    creds = FakeCredentials()

    seen_pipeline_inputs: list[bytes] = []

    def _pipeline(data: bytes) -> GeneratedImage:
        seen_pipeline_inputs.append(data)
        return normalize_generated(data)

    adapter = FakeAdapter(Provider.GEMINI)
    await run_generation(
        gen,
        api_key=SecretStr("fake-ok-key-123456"),
        key_revision=uuid4(),
        adapter=adapter,
        repo=repo,  # type: ignore[arg-type]
        storage=storage,  # type: ignore[arg-type]
        credentials=creds,  # type: ignore[arg-type]
        image_pipeline=_pipeline,
    )

    assert repo.stages == [
        ("running", "caption"),
        ("running", "image"),
        ("running", "saving"),
        ("succeeded", None),
    ]
    assert len(seen_pipeline_inputs) == 1
    assert len(storage.uploads) == 1
    upload_path, _, content_type = storage.uploads[0]
    assert content_type == "image/png"
    assert upload_path.startswith(f"{user_id}/{gen['id']}/")
    assert len(repo.finish_calls) == 1
    status, error, content = repo.finish_calls[0]
    assert status == "succeeded"
    assert error is None
    assert content is not None
    assert content["caption"] == content["original_caption"]
    assert content["image_path"] == upload_path
    assert content["image_width"] == 1024
    assert content["image_height"] == 1024
    assert content["is_favorite"] is False
    assert isinstance(CaptionRequest, type) and isinstance(ImageRequest, type)


async def test_cancel_observed_after_caption_stops_image_stage() -> None:
    user_id = uuid4()
    gen = _sample_gen(user_id)
    repo = InMemoryGenerationRepo(gen)
    storage = FakeStorage()
    creds = FakeCredentials()
    inner = FakeAdapter(Provider.GEMINI)
    image_called = False

    class CancelDuringCaptionAdapter:
        provider = Provider.GEMINI

        async def verify_credentials(self, key: SecretStr, *, timeout_s: float) -> None:
            await inner.verify_credentials(key, timeout_s=timeout_s)

        async def generate_caption(
            self, key: SecretStr, req: CaptionRequest, *, timeout_s: float
        ) -> Any:
            res = await inner.generate_caption(key, req, timeout_s=timeout_s)
            repo.canceled = True
            return res

        async def generate_image(
            self, key: SecretStr, req: ImageRequest, *, timeout_s: float
        ) -> Any:
            nonlocal image_called
            image_called = True
            return await inner.generate_image(key, req, timeout_s=timeout_s)

    await run_generation(
        gen,
        api_key=SecretStr("fake-ok-key-123456"),
        key_revision=uuid4(),
        adapter=CancelDuringCaptionAdapter(),
        repo=repo,  # type: ignore[arg-type]
        storage=storage,  # type: ignore[arg-type]
        credentials=creds,  # type: ignore[arg-type]
    )

    assert not image_called
    assert repo.finish_calls == []
    assert storage.uploads == []


async def test_finish_returning_false_triggers_object_removal() -> None:
    user_id = uuid4()
    gen = _sample_gen(user_id)
    repo = InMemoryGenerationRepo(gen, finish_result=False)
    storage = FakeStorage()
    creds = FakeCredentials()

    await run_generation(
        gen,
        api_key=SecretStr("fake-ok-key-123456"),
        key_revision=uuid4(),
        adapter=FakeAdapter(Provider.GEMINI),
        repo=repo,  # type: ignore[arg-type]
        storage=storage,  # type: ignore[arg-type]
        credentials=creds,  # type: ignore[arg-type]
    )

    assert len(storage.uploads) == 1
    uploaded_path = storage.uploads[0][0]
    assert storage.removals == [[uploaded_path]]


async def test_cancelled_error_during_call_ends_without_writing_status() -> None:
    user_id = uuid4()
    gen = _sample_gen(user_id)
    repo = InMemoryGenerationRepo(gen)
    storage = FakeStorage()
    creds = FakeCredentials()

    class CancelledCaptionAdapter:
        provider = Provider.GEMINI

        async def verify_credentials(self, key: SecretStr, *, timeout_s: float) -> None:
            _ = (key, timeout_s)

        async def generate_caption(
            self, key: SecretStr, req: CaptionRequest, *, timeout_s: float
        ) -> Any:
            _ = (key, req, timeout_s)
            raise asyncio.CancelledError

        async def generate_image(
            self, key: SecretStr, req: ImageRequest, *, timeout_s: float
        ) -> Any:
            raise AssertionError("should not reach image")

    with pytest.raises(asyncio.CancelledError):
        await run_generation(
            gen,
            api_key=SecretStr("fake-ok-key-123456"),
            key_revision=uuid4(),
            adapter=CancelledCaptionAdapter(),
            repo=repo,  # type: ignore[arg-type]
            storage=storage,  # type: ignore[arg-type]
            credentials=creds,  # type: ignore[arg-type]
        )

    assert repo.finish_calls == []
    assert repo.stages == [("running", "caption")]


async def test_image_failure_saves_caption_only_and_marks_partial_and_invalid_key() -> None:
    user_id = uuid4()
    gen = _sample_gen(user_id)
    repo = InMemoryGenerationRepo(gen)
    storage = FakeStorage()
    creds = FakeCredentials()
    rev = uuid4()
    inner = FakeAdapter(Provider.GEMINI)

    class InvalidImageAdapter:
        provider = Provider.GEMINI

        async def verify_credentials(self, key: SecretStr, *, timeout_s: float) -> None:
            await inner.verify_credentials(key, timeout_s=timeout_s)

        async def generate_caption(
            self, key: SecretStr, req: CaptionRequest, *, timeout_s: float
        ) -> Any:
            return await inner.generate_caption(key, req, timeout_s=timeout_s)

        async def generate_image(
            self, key: SecretStr, req: ImageRequest, *, timeout_s: float
        ) -> Any:
            _ = (key, req, timeout_s)
            raise ProviderError("provider.invalid_credentials")

    await run_generation(
        gen,
        api_key=SecretStr("fake-ok-key-123456"),
        key_revision=rev,
        adapter=InvalidImageAdapter(),
        repo=repo,  # type: ignore[arg-type]
        storage=storage,  # type: ignore[arg-type]
        credentials=creds,  # type: ignore[arg-type]
    )

    assert creds.invalidated == [(user_id, Provider.GEMINI, rev)]
    assert len(repo.finish_calls) == 1
    status, error, content = repo.finish_calls[0]
    assert status == "partially_succeeded"
    assert error is not None
    assert error["code"] == "provider.invalid_credentials"
    assert error["message"] == PROVIDER_MESSAGES["provider.invalid_credentials"]
    assert content is not None
    assert content["image_path"] is None
    assert content["image_width"] is None
    assert content["image_height"] is None


async def test_unexpected_error_marks_generation_failed_instead_of_stuck_running() -> None:
    user_id = uuid4()
    gen = _sample_gen(user_id)
    repo = InMemoryGenerationRepo(gen)
    creds = FakeCredentials()

    class BrokenStorage(FakeStorage):
        async def upload(self, path: str, data: bytes, content_type: str) -> None:
            raise RuntimeError("storage unavailable")

    storage = BrokenStorage()

    with pytest.raises(RuntimeError, match="storage unavailable"):
        await run_generation(
            gen,
            api_key=SecretStr("fake-ok-key-123456"),
            key_revision=uuid4(),
            adapter=FakeAdapter(Provider.GEMINI),
            repo=repo,  # type: ignore[arg-type]
            storage=storage,  # type: ignore[arg-type]
            credentials=creds,  # type: ignore[arg-type]
        )

    assert len(repo.finish_calls) == 1
    status, error, content = repo.finish_calls[0]
    assert status == "failed"
    assert error is not None
    assert error["code"] == "internal.error"
    assert content is None
    assert repo.row["status"] == "failed"


class _LostReplyRepo(InMemoryGenerationRepo):
    """Repo whose finish RPC commits (or not) and then loses the reply."""

    commit_before_error: bool = True

    async def finish(
        self,
        generation_id: UUID,
        status: str,
        error: dict[str, Any] | None,
        content: dict[str, Any] | None,
    ) -> bool:
        if self.commit_before_error and status != "failed":
            await super().finish(generation_id, status, error, content)
        else:
            self.finish_calls.append((status, error, content))
        raise ConnectionError("reply lost")


@pytest.mark.parametrize("committed", [True, False])
async def test_finish_with_unknown_outcome_keeps_image_only_if_committed(committed: bool) -> None:
    gen = _sample_gen(uuid4())
    repo = _LostReplyRepo(gen)
    repo.commit_before_error = committed
    storage = FakeStorage()

    with pytest.raises(ConnectionError):
        await run_generation(
            gen,
            api_key=SecretStr("fake-ok-key-123456"),
            key_revision=uuid4(),
            adapter=FakeAdapter(Provider.GEMINI),
            repo=repo,  # type: ignore[arg-type]
            storage=storage,  # type: ignore[arg-type]
            credentials=FakeCredentials(),  # type: ignore[arg-type]
        )

    uploaded_path = storage.uploads[0][0]
    if committed:
        assert repo.row["status"] == "succeeded"
        assert storage.removals == []
    else:
        assert storage.removals == [[uploaded_path]]


class _RecordingImageAdapter:
    """FakeAdapter wrapper that records every ImageRequest it receives."""

    def __init__(self, provider: Provider) -> None:
        self._inner = FakeAdapter(provider)
        self.provider = provider
        self.image_requests: list[ImageRequest] = []

    async def verify_credentials(self, key: SecretStr, *, timeout_s: float) -> None:
        await self._inner.verify_credentials(key, timeout_s=timeout_s)

    async def generate_caption(
        self, key: SecretStr, req: CaptionRequest, *, timeout_s: float
    ) -> Any:
        return await self._inner.generate_caption(key, req, timeout_s=timeout_s)

    async def generate_image(self, key: SecretStr, req: ImageRequest, *, timeout_s: float) -> Any:
        self.image_requests.append(req)
        return await self._inner.generate_image(key, req, timeout_s=timeout_s)


def _image_entry(size_step: int | None) -> Any:
    from app.providers.catalog import ModelEntry
    from app.schemas.models import ModelKind

    return ModelEntry(
        id="fake-image-openai",
        provider=Provider.OPENAI,
        kind=ModelKind.IMAGE,
        display_name="Fake OpenAI Image",
        aspect_ratios=("1:1", "4:5", "1.91:1"),
        size_step=size_step,
    )


@pytest.mark.parametrize(
    ("platform", "requested", "saved"),
    [
        ("instagram", (1088, 1360), (1080, 1350)),
        ("facebook", (1088, 1088), (1080, 1080)),
        ("linkedin", (1200, 640), (1200, 627)),
    ],
)
async def test_exact_size_model_is_asked_for_rounded_size_and_saves_platform_size(
    platform: str, requested: tuple[int, int], saved: tuple[int, int]
) -> None:
    user_id = uuid4()
    gen = {**_sample_gen(user_id), "platform": platform, "provider": "openai"}
    repo = InMemoryGenerationRepo(gen)
    storage = FakeStorage()
    adapter = _RecordingImageAdapter(Provider.OPENAI)

    await run_generation(
        gen,
        api_key=SecretStr("fake-ok-key-123456"),
        key_revision=uuid4(),
        adapter=adapter,  # type: ignore[arg-type]
        repo=repo,  # type: ignore[arg-type]
        storage=storage,  # type: ignore[arg-type]
        credentials=FakeCredentials(),
        image_model_entry=_image_entry(size_step=16),
    )

    assert [r.size for r in adapter.image_requests] == [requested]
    _, png, _ = storage.uploads[0]
    from io import BytesIO

    from PIL import Image

    with Image.open(BytesIO(png)) as stored:
        assert stored.size == saved
    status, _, content = repo.finish_calls[0]
    assert status == "succeeded"
    assert content is not None
    assert (content["image_width"], content["image_height"]) == saved


async def test_without_a_catalog_entry_the_runner_asks_for_the_ratio_only() -> None:
    user_id = uuid4()
    gen = _sample_gen(user_id)  # instagram
    repo = InMemoryGenerationRepo(gen)
    adapter = _RecordingImageAdapter(Provider.GEMINI)

    await run_generation(
        gen,
        api_key=SecretStr("fake-ok-key-123456"),
        key_revision=uuid4(),
        adapter=adapter,  # type: ignore[arg-type]
        repo=repo,  # type: ignore[arg-type]
        storage=FakeStorage(),  # type: ignore[arg-type]
        credentials=FakeCredentials(),
    )

    assert [(r.aspect_ratio, r.size) for r in adapter.image_requests] == [("4:5", None)]
    _, _, content = repo.finish_calls[0]
    assert content is not None
    assert (content["image_width"], content["image_height"]) == (1080, 1350)


# --- logo overlay (feature 011, US2) ---------------------------------------------------------


def _red_logo_png() -> bytes:
    from io import BytesIO

    from PIL import Image

    buf = BytesIO()
    Image.new("RGBA", (200, 200), (255, 0, 0, 255)).save(buf, format="PNG")
    return buf.getvalue()


class _FakeLogoSource:
    def __init__(self, data: bytes | None, log: list[str]) -> None:
        self._data = data
        self._log = log
        self.fetches: list[tuple[UUID, str, str]] = []

    async def fetch(self, kit_id: UUID, kind: str, storage_path: str) -> bytes | None:
        self._log.append("fetch")
        self.fetches.append((kit_id, kind, storage_path))
        return self._data


class _OrderedAdapter(_RecordingImageAdapter):
    def __init__(self, provider: Provider, log: list[str]) -> None:
        super().__init__(provider)
        self._log = log

    async def generate_image(self, key: SecretStr, req: ImageRequest, *, timeout_s: float) -> Any:
        self._log.append("generate_image")
        return await super().generate_image(key, req, timeout_s=timeout_s)


def _overlay_gen(user_id: UUID) -> dict[str, Any]:
    gen = _sample_gen(user_id)
    gen["logo_overlay"] = {"logo": "primary", "position": "bottom_right"}
    gen["brand_kit_snapshot"] = {
        **gen["brand_kit_snapshot"],
        "logos": [{"kind": "primary", "storage_path": f"{user_id}/brand-kits/k/primary.png"}],
    }
    return gen


async def _run_overlay(gen: dict[str, Any], logo: bytes | None) -> tuple[Any, ...]:
    log: list[str] = []
    repo = InMemoryGenerationRepo(gen)
    storage = FakeStorage()
    adapter = _OrderedAdapter(Provider.GEMINI, log)
    source = _FakeLogoSource(logo, log)
    await run_generation(
        gen,
        api_key=SecretStr("fake-ok-key-123456"),
        key_revision=uuid4(),
        adapter=adapter,  # type: ignore[arg-type]
        repo=repo,  # type: ignore[arg-type]
        storage=storage,  # type: ignore[arg-type]
        credentials=FakeCredentials(),
        logo_source=source,
    )
    return repo, storage, adapter, source, log


async def test_overlay_fetches_the_snapshot_logo_before_the_image_call() -> None:
    user_id = uuid4()
    gen = _overlay_gen(user_id)
    repo, storage, _, source, log = await _run_overlay(gen, _red_logo_png())

    assert log == ["fetch", "generate_image"]
    kit_id = UUID(gen["brand_kit_snapshot"]["id"])
    assert source.fetches == [(kit_id, "primary", f"{user_id}/brand-kits/k/primary.png")]
    status, error, content = repo.finish_calls[0]
    assert (status, error) == ("succeeded", None)
    from io import BytesIO

    from PIL import Image

    with Image.open(BytesIO(storage.uploads[0][1])) as stored:
        assert stored.convert("RGB").getpixel((1032, 1302)) == (255, 0, 0)
    assert content is not None


@pytest.mark.parametrize("logo", [None, b"not an image"], ids=["gone", "undecodable"])
async def test_missing_or_bad_logo_saves_caption_and_skips_the_image_call(
    logo: bytes | None,
) -> None:
    gen = _overlay_gen(uuid4())
    repo, storage, adapter, _, log = await _run_overlay(gen, logo)

    assert "generate_image" not in log
    assert adapter.image_requests == []
    assert storage.uploads == []
    assert len(repo.finish_calls) == 1
    status, error, content = repo.finish_calls[0]
    assert status == "partially_succeeded"
    assert error is not None
    assert error["code"] == "brand_kit.logo_missing"
    assert error["details"] == {"logo": "primary"}
    assert content is not None
    assert content["caption"]
    assert content["image_path"] is None


async def test_overlay_without_the_kind_in_the_snapshot_is_logo_missing() -> None:
    gen = _overlay_gen(uuid4())
    gen["brand_kit_snapshot"]["logos"] = []
    repo, _, adapter, source, _ = await _run_overlay(gen, _red_logo_png())

    assert source.fetches == []
    assert adapter.image_requests == []
    status, error, _ = repo.finish_calls[0]
    assert status == "partially_succeeded"
    assert error is not None and error["code"] == "brand_kit.logo_missing"


async def test_image_request_never_carries_bytes_sc003() -> None:
    import dataclasses

    gen = _overlay_gen(uuid4())
    _, _, adapter, _, _ = await _run_overlay(gen, _red_logo_png())

    assert len(adapter.image_requests) == 1
    for f in dataclasses.fields(adapter.image_requests[0]):
        value = getattr(adapter.image_requests[0], f.name)
        assert not isinstance(value, bytes | bytearray | memoryview), f.name
        assert value is None or isinstance(value, str | tuple)
