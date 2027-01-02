"""Unit tests for GenerationService.regenerate check order, hash scope, and payload (T011)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.auth.deps import CurrentUser
from app.config import Settings
from app.errors import (
    AUTH_TOKEN_EXPIRED,
    BRAND_KIT_LOGO_MISSING,
    IDEMPOTENCY_KEY_REUSED,
    ApiError,
)
from app.generation.idempotency import request_hash_for
from app.generation.runner import JobRunner
from app.generation.service import GenerationService
from app.repositories.generations import StartResult
from app.schemas.content import RegenerateRequest
from app.schemas.credentials import Provider
from app.services.credentials import StoredKey

pytestmark = pytest.mark.anyio

_USER_ID = UUID("11111111-1111-4111-8111-111111111111")
_KIT_ID = UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
_CONTENT_ID = UUID("33333333-3333-4333-8333-333333333333")
_GEN_ID = UUID("22222222-2222-4222-8222-222222222222")


def _settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="development",
        supabase_url="http://127.0.0.1:54321",  # type: ignore[arg-type]
        supabase_anon_key="anon-key",  # type: ignore[arg-type]
        supabase_service_role_key="service-role-key",  # type: ignore[arg-type]
        database_url="postgresql://postgres:postgres@127.0.0.1:54322/postgres",  # type: ignore[arg-type]
        cors_origins=["http://localhost:3000"],
        fake_providers=True,
    )


def _user(expires_in_s: float = 3600.0) -> CurrentUser:
    return CurrentUser(
        id=_USER_ID,
        email="u@example.test",
        access_token="tok",
        expires_at=datetime.now(UTC) + timedelta(seconds=expires_in_s),
    )


def _source_row(**gen_overrides: object) -> dict[str, Any]:
    gen: dict[str, Any] = {
        "brand_kit_id": str(_KIT_ID),
        "platform": "linkedin",
        "provider": "gemini",
        "text_model": "fake-text-gemini",
        "image_model": "fake-image-gemini",
        "brief": "Original brief for our quarterly release.",
        "goal": "announcement",
        "call_to_action": "Read the changelog",
        "include_hashtags": False,
        "output": "caption_and_image",
        "logo_overlay": None,
        "status": "succeeded",
        "prompt_version": "v1",
    }
    gen.update(gen_overrides)
    return {
        "id": str(_CONTENT_ID),
        "user_id": str(_USER_ID),
        "generation_id": str(uuid4()),
        "caption": "Old caption",
        "original_caption": "Old caption",
        "hashtags": [],
        "image_path": f"{_USER_ID}/g/c.png",
        "image_width": 1200,
        "image_height": 627,
        "generations": gen,
    }


def _gen_out_row(request_hash: str, status: str = "queued") -> dict[str, Any]:
    return {
        "id": str(_GEN_ID),
        "user_id": str(_USER_ID),
        "status": status,
        "stage": None,
        "platform": "linkedin",
        "provider": "gemini",
        "text_model": "fake-text-gemini",
        "image_model": "fake-image-gemini",
        "error": None,
        "content_id": None,
        "request_hash": request_hash,
        "created_at": "2026-12-20T10:00:00Z",
        "started_at": None,
        "finished_at": None,
    }


def _req(**overrides: object) -> RegenerateRequest:
    data: dict[str, object] = {
        "scope": "caption",
        "brand_kit_id": _KIT_ID,
        "provider": Provider.GEMINI,
        "text_model": "fake-text-gemini",
        "image_model": None,
        "logo_overlay": None,
    }
    data.update(overrides)
    return RegenerateRequest.model_validate(data)


@dataclass
class _StubRepo:
    source: dict[str, Any] | None = None
    existing_by_key: dict[str, Any] | None = None
    start_result: StartResult | None = None
    calls: list[str] = field(default_factory=list)
    storage_full: bool = False
    captured_rows: list[dict[str, Any]] = field(default_factory=list)
    captured_hashes: list[str] = field(default_factory=list)

    async def source_for(self, content_id: UUID) -> dict[str, Any] | None:
        self.calls.append(f"source_for:{content_id}")
        return self.source

    async def find_by_key(self, idem_key: str) -> dict[str, Any] | None:
        self.calls.append(f"find_by_key:{idem_key}")
        return self.existing_by_key

    async def image_storage_full(self) -> bool:
        return self.storage_full

    async def start(
        self,
        row: dict[str, Any],
        idem_key: str | None,
        request_hash: str,
        *,
        slot_available: bool = True,
    ) -> StartResult:
        _ = idem_key, slot_available
        self.calls.append("start")
        self.captured_rows.append(dict(row))
        self.captured_hashes.append(request_hash)
        assert self.start_result is not None
        return self.start_result


class _StubRunner(JobRunner):
    def __init__(self) -> None:
        super().__init__()
        self.submitted: list[UUID] = []

    def submit(  # type: ignore[override]
        self, gen_id: UUID, coro: Any, *, user_id: UUID | None = None
    ) -> None:
        _ = user_id
        coro.close()
        self.submitted.append(gen_id)


class _RecordingRegistry:
    def __init__(self, calls: list[str]) -> None:
        self.calls = calls

    def require_selection(
        self, provider: Provider, text_model: str, image_model: str | None, output: str
    ) -> Any:
        self.calls.append(f"registry:{output}")

        @dataclass(frozen=True)
        class _Sel:
            provider: Provider
            text_model: str
            image_model: str | None

        return _Sel(provider=provider, text_model=text_model, image_model=image_model)

    def get(self, _model_id: str) -> None:
        return None


class _RecordingKits:
    def __init__(self, calls: list[str], logos: list[dict[str, Any]] | None = None) -> None:
        self.calls = calls
        self.logos = logos if logos is not None else []

    async def snapshot_for_kit(self, kit_id: UUID) -> dict[str, Any]:
        self.calls.append(f"kit:{kit_id}")
        return {"id": str(kit_id), "name": "Brand", "logos": self.logos}


class _RecordingCreds:
    def __init__(self, calls: list[str]) -> None:
        self.calls = calls

    async def get_key_for_job(self, *_args: Any) -> StoredKey:
        self.calls.append("creds")
        return StoredKey(key="fake-ok", revision=1, key_hint="…ok", status="valid")


async def test_missing_source_returns_404_before_replay_and_token_checks() -> None:
    repo = _StubRepo(source=None, existing_by_key=_gen_out_row("a" * 64, "succeeded"))
    runner = _StubRunner()
    calls = repo.calls
    adapter_calls = 0

    def adapter_factory(*_a: Any, **_kw: Any) -> Any:
        nonlocal adapter_calls
        adapter_calls += 1
        return None

    svc = GenerationService(
        repo=repo,  # type: ignore[arg-type]
        user=_user(expires_in_s=10.0),
        settings=_settings(),
        registry=_RecordingRegistry(calls),  # type: ignore[arg-type]
        brand_kits=_RecordingKits(calls),  # type: ignore[arg-type]
        credentials=_RecordingCreds(calls),  # type: ignore[arg-type]
        job_runner=runner,
        adapter_factory=adapter_factory,
    )

    with pytest.raises(ApiError) as exc_info:
        await svc.regenerate(_CONTENT_ID, _req(), "idem-key-1234")
    assert exc_info.value.status == 404
    assert exc_info.value.code == "content.not_found"
    assert calls == [f"source_for:{_CONTENT_ID}"]
    assert adapter_calls == 0
    assert runner.submitted == []


async def test_replay_uses_content_regenerate_hash_scope_before_token_check() -> None:
    req = _req(scope="caption")
    expected_hash = request_hash_for(f"content.regenerate.v1:{_CONTENT_ID}", req)
    repo = _StubRepo(
        source=_source_row(),
        existing_by_key=_gen_out_row(expected_hash, status="succeeded"),
    )
    runner = _StubRunner()
    calls = repo.calls
    adapter_calls = 0

    def adapter_factory(*_a: Any, **_kw: Any) -> Any:
        nonlocal adapter_calls
        adapter_calls += 1
        return None

    svc = GenerationService(
        repo=repo,  # type: ignore[arg-type]
        user=_user(expires_in_s=10.0),
        settings=_settings(),
        registry=_RecordingRegistry(calls),  # type: ignore[arg-type]
        brand_kits=_RecordingKits(calls),  # type: ignore[arg-type]
        credentials=_RecordingCreds(calls),  # type: ignore[arg-type]
        job_runner=runner,
        adapter_factory=adapter_factory,
    )

    out, replayed = await svc.regenerate(_CONTENT_ID, req, "idem-regen-001")
    assert replayed is True
    assert out.id == _GEN_ID
    assert calls == [f"source_for:{_CONTENT_ID}", "find_by_key:idem-regen-001"]
    assert adapter_calls == 0
    assert runner.submitted == []


async def test_different_hash_returns_409_before_token_check() -> None:
    repo = _StubRepo(
        source=_source_row(),
        existing_by_key=_gen_out_row("0" * 64, status="succeeded"),
    )
    runner = _StubRunner()
    svc = GenerationService(
        repo=repo,  # type: ignore[arg-type]
        user=_user(expires_in_s=10.0),
        settings=_settings(),
        registry=_RecordingRegistry(repo.calls),  # type: ignore[arg-type]
        brand_kits=_RecordingKits(repo.calls),  # type: ignore[arg-type]
        credentials=_RecordingCreds(repo.calls),  # type: ignore[arg-type]
        job_runner=runner,
        adapter_factory=lambda *_a, **_kw: None,  # type: ignore[arg-type,return-value]
    )

    with pytest.raises(ApiError) as exc_info:
        await svc.regenerate(_CONTENT_ID, _req(), "idem-regen-001")
    assert exc_info.value.status == 409
    assert exc_info.value.code == IDEMPOTENCY_KEY_REUSED
    assert repo.calls == [f"source_for:{_CONTENT_ID}", "find_by_key:idem-regen-001"]


async def test_short_token_lifetime_raises_401_before_model_kit_creds() -> None:
    repo = _StubRepo(source=_source_row())
    runner = _StubRunner()
    svc = GenerationService(
        repo=repo,  # type: ignore[arg-type]
        user=_user(expires_in_s=359.0),
        settings=_settings(),
        registry=_RecordingRegistry(repo.calls),  # type: ignore[arg-type]
        brand_kits=_RecordingKits(repo.calls),  # type: ignore[arg-type]
        credentials=_RecordingCreds(repo.calls),  # type: ignore[arg-type]
        job_runner=runner,
        adapter_factory=lambda *_a, **_kw: None,  # type: ignore[arg-type,return-value]
    )

    with pytest.raises(ApiError) as exc_info:
        await svc.regenerate(_CONTENT_ID, _req(), None)
    assert exc_info.value.status == 401
    assert exc_info.value.code == AUTH_TOKEN_EXPIRED
    assert repo.calls == [f"source_for:{_CONTENT_ID}"]


@pytest.mark.parametrize(
    ("scope", "image_model", "expected_output"),
    [
        ("caption", None, "caption"),
        ("image", "fake-image-gemini", "caption_and_image"),
        ("both", "fake-image-gemini", "caption_and_image"),
    ],
)
async def test_check_order_copied_fields_and_output_by_scope(
    scope: str,
    image_model: str | None,
    expected_output: str,
) -> None:
    req = _req(scope=scope, image_model=image_model)
    expected_hash = request_hash_for(f"content.regenerate.v1:{_CONTENT_ID}", req)
    repo = _StubRepo(
        source=_source_row(),
        start_result=StartResult(
            outcome="created",
            row=_gen_out_row(expected_hash, status="queued"),
        ),
    )
    runner = _StubRunner()
    adapter_calls = 0

    def adapter_factory(*_a: Any, **_kw: Any) -> Any:
        nonlocal adapter_calls
        adapter_calls += 1
        return None

    svc = GenerationService(
        repo=repo,  # type: ignore[arg-type]
        user=_user(),
        settings=_settings(),
        registry=_RecordingRegistry(repo.calls),  # type: ignore[arg-type]
        brand_kits=_RecordingKits(repo.calls),  # type: ignore[arg-type]
        credentials=_RecordingCreds(repo.calls),  # type: ignore[arg-type]
        job_runner=runner,
        adapter_factory=adapter_factory,
    )

    out, replayed = await svc.regenerate(_CONTENT_ID, req, "idem-order-1234")
    assert replayed is False
    assert out.id == _GEN_ID
    assert repo.calls == [
        f"source_for:{_CONTENT_ID}",
        "find_by_key:idem-order-1234",
        f"registry:{expected_output}",
        f"kit:{_KIT_ID}",
        "creds",
        "start",
    ]
    assert repo.captured_hashes == [expected_hash]
    assert adapter_calls == 1
    assert runner.submitted == [_GEN_ID]

    payload = repo.captured_rows[0]
    assert payload["source_content_id"] == str(_CONTENT_ID)
    assert payload["regenerate_scope"] == scope
    assert payload["output"] == expected_output
    assert payload["brief"] == "Original brief for our quarterly release."
    assert payload["goal"] == "announcement"
    assert payload["call_to_action"] == "Read the changelog"
    assert payload["include_hashtags"] is False
    assert payload["platform"] == "linkedin"
    assert payload["brand_kit_id"] == str(_KIT_ID)
    assert payload["provider"] == "gemini"
    assert payload["text_model"] == "fake-text-gemini"
    assert payload["image_model"] == image_model


async def test_no_adapter_call_when_start_outcome_is_not_created() -> None:
    req = _req()
    repo = _StubRepo(
        source=_source_row(),
        start_result=StartResult(outcome="rate_limited.per_minute", retry_after_s=15),
    )
    runner = _StubRunner()
    adapter_calls = 0

    def adapter_factory(*_a: Any, **_kw: Any) -> Any:
        nonlocal adapter_calls
        adapter_calls += 1
        return None

    svc = GenerationService(
        repo=repo,  # type: ignore[arg-type]
        user=_user(),
        settings=_settings(),
        registry=_RecordingRegistry(repo.calls),  # type: ignore[arg-type]
        brand_kits=_RecordingKits(repo.calls),  # type: ignore[arg-type]
        credentials=_RecordingCreds(repo.calls),  # type: ignore[arg-type]
        job_runner=runner,
        adapter_factory=adapter_factory,
    )

    with pytest.raises(ApiError) as exc_info:
        await svc.regenerate(_CONTENT_ID, req, None)
    assert exc_info.value.status == 429
    assert adapter_calls == 0
    assert runner.submitted == []


async def test_missing_overlay_logo_raises_422_before_creds_and_start() -> None:
    req = _req(
        scope="image",
        image_model="fake-image-gemini",
        logo_overlay={"logo": "light", "position": "bottom_right"},
    )
    repo = _StubRepo(source=_source_row())
    runner = _StubRunner()
    svc = GenerationService(
        repo=repo,  # type: ignore[arg-type]
        user=_user(),
        settings=_settings(),
        registry=_RecordingRegistry(repo.calls),  # type: ignore[arg-type]
        brand_kits=_RecordingKits(repo.calls, logos=[{"kind": "primary"}]),  # type: ignore[arg-type]
        credentials=_RecordingCreds(repo.calls),  # type: ignore[arg-type]
        job_runner=runner,
        adapter_factory=lambda *_a, **_kw: None,  # type: ignore[arg-type,return-value]
    )

    with pytest.raises(ApiError) as exc_info:
        await svc.regenerate(_CONTENT_ID, req, None)
    assert exc_info.value.status == 422
    assert exc_info.value.code == BRAND_KIT_LOGO_MISSING
    assert repo.calls == [
        f"source_for:{_CONTENT_ID}",
        "registry:caption_and_image",
        f"kit:{_KIT_ID}",
    ]


@pytest.mark.parametrize(
    ("constraint", "is_source"),
    [
        ("generations_source_content_user_fkey", True),
        ("generations_brand_kit_user_fkey", False),
    ],
)
async def test_source_deleted_during_admission_is_404(constraint: str, is_source: bool) -> None:
    from postgrest.exceptions import APIError as PostgrestAPIError

    class _FailingRepo(_StubRepo):
        async def start(self, *_args: Any, **_kwargs: Any) -> StartResult:
            raise PostgrestAPIError(
                {
                    "code": "23503",
                    "message": f'insert violates foreign key constraint "{constraint}"',
                    "details": None,
                    "hint": None,
                }
            )

    repo = _FailingRepo(source=_source_row())
    runner = _StubRunner()
    svc = GenerationService(
        repo=repo,  # type: ignore[arg-type]
        user=_user(),
        settings=_settings(),
        registry=_RecordingRegistry(repo.calls),  # type: ignore[arg-type]
        brand_kits=_RecordingKits(repo.calls),  # type: ignore[arg-type]
        credentials=_RecordingCreds(repo.calls),  # type: ignore[arg-type]
        job_runner=runner,
        adapter_factory=lambda *_a, **_kw: None,  # type: ignore[arg-type,return-value]
    )

    if not is_source:
        with pytest.raises(PostgrestAPIError):
            await svc.regenerate(_CONTENT_ID, _req(), None)
        return
    with pytest.raises(ApiError) as exc_info:
        await svc.regenerate(_CONTENT_ID, _req(), None)
    assert exc_info.value.status == 404
    assert exc_info.value.code == "content.not_found"
    assert runner.submitted == []
