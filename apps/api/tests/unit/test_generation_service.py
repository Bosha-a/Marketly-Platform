"""Unit tests for GenerationService.start order of checks and outcome mapping (T011)."""

from __future__ import annotations

import contextlib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.auth.deps import CurrentUser
from app.config import Settings
from app.errors import (
    IDEMPOTENCY_KEY_REUSED,
    RATE_LIMITED_CONCURRENT,
    RATE_LIMITED_PER_MINUTE,
    ApiError,
)
from app.generation.idempotency import GENERATION_CREATE_SCOPE, request_hash_for
from app.generation.runner import JobRunner
from app.generation.service import GenerationService
from app.repositories.generations import StartResult
from app.schemas.brand_kits import Platform
from app.schemas.credentials import Provider
from app.schemas.generations import GenerationCreate
from app.services.credentials import StoredKey

pytestmark = pytest.mark.anyio

_USER_ID = UUID("11111111-1111-4111-8111-111111111111")
_KIT_ID = UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
_GEN_ID = UUID("22222222-2222-4222-8222-222222222222")


def _make_settings() -> Settings:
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


def _sample_req(**overrides: object) -> GenerationCreate:
    data: dict[str, object] = {
        "brand_kit_id": _KIT_ID,
        "platform": Platform.INSTAGRAM,
        "provider": Provider.GEMINI,
        "text_model": "fake-text-gemini",
        "image_model": "fake-image-gemini",
        "brief": "Launch our seasonal espresso blend this Friday.",
        "goal": "promotion",
        "include_hashtags": True,
        "output": "caption_and_image",
    }
    data.update(overrides)
    return GenerationCreate.model_validate(data)


def _gen_row(request_hash: str, status: str = "succeeded") -> dict[str, Any]:
    return {
        "id": str(_GEN_ID),
        "user_id": str(_USER_ID),
        "status": status,
        "stage": None,
        "platform": "instagram",
        "provider": "gemini",
        "text_model": "fake-text-gemini",
        "image_model": "fake-image-gemini",
        "error": None,
        "content_id": "33333333-3333-4333-8333-333333333333",
        "request_hash": request_hash,
        "created_at": "2026-12-14T12:00:00Z",
        "started_at": "2026-12-14T12:00:01Z",
        "finished_at": "2026-12-14T12:00:05Z",
    }


@dataclass
class _StubRepo:
    existing_by_key: dict[str, Any] | None = None
    start_result: StartResult | None = None
    calls: list[str] = field(default_factory=list)
    storage_full: bool = False
    slot_flags: list[bool] = field(default_factory=list)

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
        _ = row, idem_key, request_hash
        self.calls.append("start")
        self.slot_flags.append(slot_available)
        assert self.start_result is not None
        return self.start_result

    async def cancel(self, generation_id: UUID) -> dict[str, Any] | None:
        self.calls.append(f"cancel:{generation_id}")
        return None


class _StubRunner(JobRunner):
    """Real slot accounting; submitted jobs are recorded, never run, and keep their slot."""

    def __init__(self) -> None:
        super().__init__()
        self.submitted: list[UUID] = []
        self.submitted_users: list[UUID | None] = []

    def submit(  # type: ignore[override]
        self, gen_id: UUID, coro: Any, *, user_id: UUID | None = None
    ) -> None:
        coro.close()
        self.submitted.append(gen_id)
        self.submitted_users.append(user_id)


class _FailIfCalledRegistry:
    def require_selection(self, *_args: Any) -> Any:
        raise AssertionError("registry.require_selection should not be called")


class _PassRegistry:
    def require_selection(
        self, provider: Provider, text_model: str, image_model: str | None, _out: str
    ) -> Any:
        @dataclass(frozen=True)
        class _Sel:
            provider: Provider
            text_model: str
            image_model: str | None

        return _Sel(provider=provider, text_model=text_model, image_model=image_model)

    def get(self, _model_id: str) -> None:
        return None


class _FailIfCalledBrandKits:
    async def snapshot_for_kit(self, _kit_id: UUID) -> dict[str, Any]:
        raise AssertionError("brand_kits.snapshot_for_kit should not be called")


class _PassBrandKits:
    async def snapshot_for_kit(self, kit_id: UUID) -> dict[str, Any]:
        return {"id": str(kit_id), "name": "Kit", "logos": []}


class _FailIfCalledCreds:
    async def get_key_for_job(self, *_args: Any) -> StoredKey:
        raise AssertionError("credentials.get_key_for_job should not be called")


class _PassCreds:
    async def get_key_for_job(self, *_args: Any) -> StoredKey:
        return StoredKey(key="fake-ok", revision=1, key_hint="…ok", status="valid")


def _make_user(expires_in_s: float = 3600.0) -> CurrentUser:
    return CurrentUser(
        id=_USER_ID,
        email="u@example.test",
        access_token="tok",
        expires_at=datetime.now(UTC) + timedelta(seconds=expires_in_s),
    )


async def test_replay_lookup_hits_before_token_registry_kit_cred_and_start() -> None:
    req = _sample_req()
    rhash = request_hash_for(GENERATION_CREATE_SCOPE, req)
    repo = _StubRepo(existing_by_key=_gen_row(rhash))
    runner = _StubRunner()

    svc = GenerationService(
        repo=repo,  # type: ignore[arg-type]
        user=_make_user(expires_in_s=10.0),  # Would fail token check if it ran!
        settings=_make_settings(),
        registry=_FailIfCalledRegistry(),  # type: ignore[arg-type]
        brand_kits=_FailIfCalledBrandKits(),  # type: ignore[arg-type]
        credentials=_FailIfCalledCreds(),  # type: ignore[arg-type]
        job_runner=runner,  # type: ignore[arg-type]
        adapter_factory=lambda *_a, **_kw: None,  # type: ignore[arg-type,return-value]
    )

    out, replayed = await svc.start(req, "idem-key-1234")
    assert replayed is True
    assert out.id == _GEN_ID
    assert repo.calls == ["find_by_key:idem-key-1234"]
    assert runner.submitted == []


async def test_replay_lookup_different_hash_raises_409_before_other_checks() -> None:
    req = _sample_req()
    repo = _StubRepo(existing_by_key=_gen_row("f" * 64))
    runner = _StubRunner()

    svc = GenerationService(
        repo=repo,  # type: ignore[arg-type]
        user=_make_user(expires_in_s=10.0),
        settings=_make_settings(),
        registry=_FailIfCalledRegistry(),  # type: ignore[arg-type]
        brand_kits=_FailIfCalledBrandKits(),  # type: ignore[arg-type]
        credentials=_FailIfCalledCreds(),  # type: ignore[arg-type]
        job_runner=runner,  # type: ignore[arg-type]
        adapter_factory=lambda *_a, **_kw: None,  # type: ignore[arg-type,return-value]
    )

    with pytest.raises(ApiError) as exc_info:
        await svc.start(req, "idem-key-1234")
    assert exc_info.value.status == 409
    assert exc_info.value.code == IDEMPOTENCY_KEY_REUSED
    assert repo.calls == ["find_by_key:idem-key-1234"]
    assert runner.submitted == []


async def test_no_key_skips_find_by_key_and_submits_on_created() -> None:
    req = _sample_req()
    rhash = request_hash_for(GENERATION_CREATE_SCOPE, req)
    new_id = uuid4()
    row = {**_gen_row(rhash, status="queued"), "id": str(new_id), "content_id": None}
    repo = _StubRepo(start_result=StartResult(outcome="created", row=row))
    runner = _StubRunner()

    svc = GenerationService(
        repo=repo,  # type: ignore[arg-type]
        user=_make_user(),
        settings=_make_settings(),
        registry=_PassRegistry(),  # type: ignore[arg-type]
        brand_kits=_PassBrandKits(),  # type: ignore[arg-type]
        credentials=_PassCreds(),  # type: ignore[arg-type]
        job_runner=runner,  # type: ignore[arg-type]
        adapter_factory=lambda *_a, **_kw: None,  # type: ignore[arg-type,return-value]
    )

    out, replayed = await svc.start(req, None)
    assert replayed is False
    assert out.id == new_id
    assert repo.calls == ["start"]
    assert runner.submitted == [new_id]


async def test_race_replayed_outcome_from_start_returns_replay_without_job() -> None:
    req = _sample_req()
    rhash = request_hash_for(GENERATION_CREATE_SCOPE, req)
    repo = _StubRepo(
        existing_by_key=None,
        start_result=StartResult(outcome="replayed", row=_gen_row(rhash)),
    )
    runner = _StubRunner()

    svc = GenerationService(
        repo=repo,  # type: ignore[arg-type]
        user=_make_user(),
        settings=_make_settings(),
        registry=_PassRegistry(),  # type: ignore[arg-type]
        brand_kits=_PassBrandKits(),  # type: ignore[arg-type]
        credentials=_PassCreds(),  # type: ignore[arg-type]
        job_runner=runner,  # type: ignore[arg-type]
        adapter_factory=lambda *_a, **_kw: None,  # type: ignore[arg-type,return-value]
    )

    out, replayed = await svc.start(req, "idem-race-1234")
    assert replayed is True
    assert out.id == _GEN_ID
    assert repo.calls == ["find_by_key:idem-race-1234", "start"]
    assert runner.submitted == []


async def test_race_key_reused_from_start_raises_409() -> None:
    req = _sample_req()
    repo = _StubRepo(
        existing_by_key=None,
        start_result=StartResult(outcome="key_reused"),
    )
    runner = _StubRunner()

    svc = GenerationService(
        repo=repo,  # type: ignore[arg-type]
        user=_make_user(),
        settings=_make_settings(),
        registry=_PassRegistry(),  # type: ignore[arg-type]
        brand_kits=_PassBrandKits(),  # type: ignore[arg-type]
        credentials=_PassCreds(),  # type: ignore[arg-type]
        job_runner=runner,  # type: ignore[arg-type]
        adapter_factory=lambda *_a, **_kw: None,  # type: ignore[arg-type,return-value]
    )

    with pytest.raises(ApiError) as exc_info:
        await svc.start(req, "idem-race-1234")
    assert exc_info.value.status == 409
    assert exc_info.value.code == IDEMPOTENCY_KEY_REUSED
    assert runner.submitted == []


async def test_rate_limited_per_minute_maps_to_429_with_retry_after_and_no_job() -> None:
    req = _sample_req()
    repo = _StubRepo(
        start_result=StartResult(outcome="rate_limited.per_minute", retry_after_s=17),
    )
    runner = _StubRunner()

    svc = GenerationService(
        repo=repo,  # type: ignore[arg-type]
        user=_make_user(),
        settings=_make_settings(),
        registry=_PassRegistry(),  # type: ignore[arg-type]
        brand_kits=_PassBrandKits(),  # type: ignore[arg-type]
        credentials=_PassCreds(),  # type: ignore[arg-type]
        job_runner=runner,  # type: ignore[arg-type]
        adapter_factory=lambda *_a, **_kw: None,  # type: ignore[arg-type,return-value]
    )

    with pytest.raises(ApiError) as exc_info:
        await svc.start(req, None)
    err = exc_info.value
    assert err.status == 429
    assert err.code == RATE_LIMITED_PER_MINUTE
    assert err.details == {"retry_after_s": 17}
    assert err.headers == {"Retry-After": "17"}
    assert "17" in err.message
    assert runner.submitted == []


async def test_rate_limited_concurrent_maps_to_429_with_retry_after_and_no_job() -> None:
    req = _sample_req()
    repo = _StubRepo(
        start_result=StartResult(outcome="rate_limited.concurrent", retry_after_s=10),
    )
    runner = _StubRunner()

    svc = GenerationService(
        repo=repo,  # type: ignore[arg-type]
        user=_make_user(),
        settings=_make_settings(),
        registry=_PassRegistry(),  # type: ignore[arg-type]
        brand_kits=_PassBrandKits(),  # type: ignore[arg-type]
        credentials=_PassCreds(),  # type: ignore[arg-type]
        job_runner=runner,  # type: ignore[arg-type]
        adapter_factory=lambda *_a, **_kw: None,  # type: ignore[arg-type,return-value]
    )

    with pytest.raises(ApiError) as exc_info:
        await svc.start(req, None)
    err = exc_info.value
    assert err.status == 429
    assert err.code == RATE_LIMITED_CONCURRENT
    assert err.details == {"retry_after_s": 10}
    assert err.headers == {"Retry-After": "10"}
    assert runner.submitted == []


async def test_replay_succeeds_even_when_token_under_360s() -> None:
    req = _sample_req()
    rhash = request_hash_for(GENERATION_CREATE_SCOPE, req)
    repo = _StubRepo(existing_by_key=_gen_row(rhash))
    runner = _StubRunner()

    svc = GenerationService(
        repo=repo,  # type: ignore[arg-type]
        user=_make_user(expires_in_s=300.0),
        settings=_make_settings(),
        registry=_FailIfCalledRegistry(),  # type: ignore[arg-type]
        brand_kits=_FailIfCalledBrandKits(),  # type: ignore[arg-type]
        credentials=_FailIfCalledCreds(),  # type: ignore[arg-type]
        job_runner=runner,  # type: ignore[arg-type]
        adapter_factory=lambda *_a, **_kw: None,  # type: ignore[arg-type,return-value]
    )

    out, replayed = await svc.start(req, "idem-expiring-300s")
    assert replayed is True
    assert out.id == _GEN_ID
    assert runner.submitted == []


def _svc_for(repo: _StubRepo, runner: _StubRunner) -> GenerationService:
    return GenerationService(
        repo=repo,  # type: ignore[arg-type]
        user=_make_user(),
        settings=_make_settings(),
        registry=_PassRegistry(),  # type: ignore[arg-type]
        brand_kits=_PassBrandKits(),  # type: ignore[arg-type]
        credentials=_PassCreds(),  # type: ignore[arg-type]
        job_runner=runner,
        adapter_factory=lambda *_a, **_kw: None,  # type: ignore[arg-type,return-value]
    )


async def test_without_a_free_slot_start_generation_is_told_and_nothing_is_canceled() -> None:
    """Owners can mark their own rows finished, so the DB count alone can't bound jobs."""
    req = _sample_req()
    repo = _StubRepo(
        start_result=StartResult(outcome="rate_limited.concurrent", retry_after_s=10),
    )
    runner = _StubRunner()
    for _ in range(3):
        assert runner.reserve(_USER_ID)

    with pytest.raises(ApiError) as exc_info:
        await _svc_for(repo, runner).start(req, None)
    err = exc_info.value
    assert err.status == 429
    assert err.code == RATE_LIMITED_CONCURRENT
    assert err.headers == {"Retry-After": "10"}
    # The refusal happens inside start_generation, before any insert: no row to cancel, and
    # the request key stays free for a retry.
    assert repo.calls == ["start"]
    assert repo.slot_flags == [False]
    assert runner.submitted == []
    assert runner.active_count(_USER_ID) == 3


async def test_replay_of_an_undispatched_queued_row_runs_it_once() -> None:
    """A lost admission response leaves a queued row with no task; the retry runs it."""
    req = _sample_req()
    rhash = request_hash_for(GENERATION_CREATE_SCOPE, req)
    queued = {**_gen_row(rhash, status="queued"), "content_id": None}
    repo = _StubRepo(
        existing_by_key=queued,
        start_result=StartResult(outcome="replayed", row=queued),
    )
    runner = _StubRunner()

    out, replayed = await _svc_for(repo, runner).start(req, "idem-key-1234")
    assert replayed is True
    assert out.id == _GEN_ID
    # The early lookup didn't short-circuit: the checks and start_generation ran first.
    assert repo.calls == ["find_by_key:idem-key-1234", "start"]
    assert runner.submitted == [_GEN_ID]
    assert runner.active_count(_USER_ID) == 1


async def test_replay_of_a_queued_row_this_process_owns_is_not_dispatched_again() -> None:
    req = _sample_req()
    rhash = request_hash_for(GENERATION_CREATE_SCOPE, req)
    queued = {**_gen_row(rhash, status="queued"), "content_id": None}
    repo = _StubRepo(
        existing_by_key=queued,
        start_result=StartResult(outcome="replayed", row=queued),
    )
    runner = _StubRunner()
    assert runner.try_claim(_GEN_ID)  # e.g. its first request is between admission and submit

    out, replayed = await _svc_for(repo, runner).start(req, "idem-key-1234")
    assert replayed is True
    assert out.id == _GEN_ID
    assert repo.calls == ["find_by_key:idem-key-1234"]  # early replay, nothing else
    assert runner.submitted == []
    assert runner.active_count(_USER_ID) == 0


async def test_created_job_keeps_its_slot_and_is_bound_to_the_user() -> None:
    req = _sample_req()
    row = {**_gen_row("a" * 64, "queued"), "id": str(uuid4()), "content_id": None}
    repo = _StubRepo(start_result=StartResult(outcome="created", row=row))
    runner = _StubRunner()

    await _svc_for(repo, runner).start(req, None)
    assert runner.submitted_users == [_USER_ID]
    assert runner.active_count(_USER_ID) == 1


@pytest.mark.parametrize(
    "result",
    [
        StartResult(outcome="replayed", row=_gen_row("a" * 64)),
        StartResult(outcome="key_reused"),
        StartResult(outcome="rate_limited.per_minute", retry_after_s=5),
        StartResult(outcome="rate_limited.concurrent", retry_after_s=10),
    ],
)
async def test_slot_is_released_when_no_job_starts(result: StartResult) -> None:
    repo = _StubRepo(start_result=result)
    runner = _StubRunner()
    with contextlib.suppress(ApiError):
        await _svc_for(repo, runner).start(_sample_req(), None)
    assert runner.submitted == []
    assert runner.active_count(_USER_ID) == 0


async def test_slot_is_released_when_start_generation_raises() -> None:
    class _BoomRepo(_StubRepo):
        async def start(self, *_args: Any, **_kwargs: Any) -> StartResult:
            raise RuntimeError("connection reset")

    runner = _StubRunner()
    with pytest.raises(RuntimeError):
        await _svc_for(_BoomRepo(), runner).start(_sample_req(), None)
    assert runner.active_count(_USER_ID) == 0


async def test_full_image_storage_is_refused_before_anything_starts() -> None:
    req = _sample_req().model_copy(update={"output": "caption_and_image"})
    repo = _StubRepo(storage_full=True)
    runner = _StubRunner()
    svc = GenerationService(
        repo=repo,  # type: ignore[arg-type]
        user=_make_user(),
        settings=_make_settings(),
        registry=_PassRegistry(),  # type: ignore[arg-type]
        brand_kits=_PassBrandKits(),  # type: ignore[arg-type]
        credentials=_PassCreds(),  # type: ignore[arg-type]
        job_runner=runner,  # type: ignore[arg-type]
        adapter_factory=lambda *_a, **_kw: None,  # type: ignore[arg-type,return-value]
    )

    with pytest.raises(ApiError) as exc_info:
        await svc.start(req, None)
    assert exc_info.value.status == 409
    assert exc_info.value.code == "storage.limit_reached"
    assert repo.calls == []
    assert runner.submitted == []
