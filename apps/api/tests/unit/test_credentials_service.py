"""Unit tests for CredentialsService verification outcomes and redaction order (T011)."""

from __future__ import annotations

import asyncio
import contextvars
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr

from app.config import Settings
from app.errors import (
    PROVIDER_INVALID_CREDENTIALS,
    PROVIDER_QUOTA_EXCEEDED,
    PROVIDER_TIMEOUT,
    PROVIDER_VERIFY_UNREACHABLE_SAVE_MESSAGE,
    ApiError,
)
from app.logging import redact
from app.schemas.credentials import CredentialStatus, Provider
from app.services.credentials.service import CredentialsService
from app.services.credentials.store import StoredKey
from app.services.credentials.verifier import VerificationFailed

pytestmark = pytest.mark.anyio


def _settings(*, verify_timeout_s: float = 8.0, fake_providers: bool = True) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="development",
        supabase_url="http://127.0.0.1:54321",  # type: ignore[arg-type]
        supabase_anon_key="anon-key",  # type: ignore[arg-type]
        supabase_service_role_key="service-role-key",  # type: ignore[arg-type]
        database_url="postgresql://postgres:postgres@127.0.0.1:54322/postgres",  # type: ignore[arg-type]
        cors_origins=["http://localhost:3000"],
        verify_timeout_s=verify_timeout_s,
        fake_providers=fake_providers,
    )


class _FakeStore:
    def __init__(self) -> None:
        self.events: list[str] = []
        self.secrets: dict[tuple[UUID, Provider], str] = {}
        self.rows: dict[tuple[UUID, Provider], CredentialStatus] = {}
        self.revisions: dict[tuple[UUID, Provider], UUID] = {}
        self.checked_at: dict[tuple[UUID, Provider], datetime] = {}
        self.save_redacted_in_ctx = False
        self.wait_s = 0

    async def admit_check(self, user_id: UUID) -> int:
        return self.wait_s

    async def save(self, user_id: UUID, provider: Provider, key: SecretStr, key_hint: str) -> UUID:
        self.events.append("store.save")
        raw = key.get_secret_value()
        self.save_redacted_in_ctx = redact(raw) == "[REDACTED]"
        self.secrets[(user_id, provider)] = raw
        self.rows[(user_id, provider)] = CredentialStatus(
            provider=provider,
            configured=True,
            key_hint=key_hint,
            status="unverified",
            last_verified_at=None,
            last_error_code=None,
        )
        revision = uuid4()
        self.revisions[(user_id, provider)] = revision
        self.checked_at.pop((user_id, provider), None)
        return revision

    async def read(self, user_id: UUID, provider: Provider) -> StoredKey | None:
        raw = self.secrets.get((user_id, provider))
        row = self.rows.get((user_id, provider))
        if raw is None or row is None or row.status is None or row.key_hint is None:
            return None
        return StoredKey(
            key=SecretStr(raw),
            revision=self.revisions[(user_id, provider)],
            key_hint=row.key_hint,
            status=row.status,
        )

    async def delete(self, user_id: UUID, provider: Provider) -> bool:
        existed = (user_id, provider) in self.rows
        self.secrets.pop((user_id, provider), None)
        self.rows.pop((user_id, provider), None)
        self.revisions.pop((user_id, provider), None)
        return existed

    async def set_status(
        self,
        user_id: UUID,
        provider: Provider,
        revision: UUID,
        status: Literal["unverified", "valid", "invalid"],
        error_code: str | None,
        verified: bool,
        checked_at: datetime,
    ) -> CredentialStatus | None:
        row = self.rows.get((user_id, provider))
        if row is None or self.revisions.get((user_id, provider)) != revision:
            return None
        # Mirrors private.set_credential_status: a later-started check wins.
        previous = self.checked_at.get((user_id, provider))
        if previous is not None and previous > checked_at:
            return None
        self.checked_at[(user_id, provider)] = checked_at
        self.rows[(user_id, provider)] = CredentialStatus(
            provider=row.provider,
            configured=True,
            key_hint=row.key_hint,
            status=status,
            last_verified_at=datetime.now(UTC) if verified else row.last_verified_at,
            last_error_code=error_code,
        )
        return self.rows[(user_id, provider)]

    async def list(self, user_id: UUID) -> list[CredentialStatus]:
        return [
            row
            for (uid, _), row in sorted(self.rows.items(), key=lambda kv: kv[0][1].value)
            if uid == user_id
        ]


class _RecordingVerifier:
    def __init__(self, *, error_code: str | None = None, delay_s: float = 0.0) -> None:
        self.error_code = error_code
        self.delay_s = delay_s
        self.calls: list[tuple[Provider, str]] = []
        self.redacted_on_entry = False

    async def verify(self, provider: Provider, key: SecretStr) -> None:
        raw = key.get_secret_value()
        self.redacted_on_entry = redact(raw) == "[REDACTED]"
        self.calls.append((provider, raw))
        if self.delay_s > 0:
            await asyncio.sleep(self.delay_s)
        if self.error_code is not None:
            raise VerificationFailed(self.error_code)


async def test_list_status_returns_all_providers_in_enum_order() -> None:
    store = _FakeStore()
    service = CredentialsService(_settings(), store=store, verifier=_RecordingVerifier())
    statuses = await service.list_status(uuid4())
    assert [s.provider for s in statuses] == [Provider.GEMINI, Provider.OPENAI]
    assert all(not s.configured for s in statuses)


async def test_save_valid_key_registers_secret_first_and_calls_only_own_provider() -> None:
    async def _run() -> None:
        uid = uuid4()
        store = _FakeStore()
        verifier = _RecordingVerifier()
        service = CredentialsService(_settings(), store=store, verifier=verifier)
        secret_value = "fake-" + "valid-" + "0" * 12

        result = await service.save(uid, Provider.OPENAI, SecretStr(secret_value))

        assert result.provider == Provider.OPENAI
        assert result.configured is True
        assert result.status == "valid"
        assert result.key_hint == "…0000"
        assert result.last_error_code is None
        assert result.last_verified_at is not None
        assert verifier.calls == [(Provider.OPENAI, secret_value)]
        assert store.save_redacted_in_ctx is True
        assert verifier.redacted_on_entry is True

    await contextvars.copy_context().run(_run)


@pytest.mark.parametrize(
    ("error_code", "expected_status", "expected_last_error"),
    [
        (PROVIDER_INVALID_CREDENTIALS, "invalid", PROVIDER_INVALID_CREDENTIALS),
        (PROVIDER_QUOTA_EXCEEDED, "valid", PROVIDER_QUOTA_EXCEEDED),
    ],
)
async def test_save_conclusive_verification_outcomes(
    error_code: str,
    expected_status: Literal["valid", "invalid"],
    expected_last_error: str,
) -> None:
    uid = uuid4()
    store = _FakeStore()
    verifier = _RecordingVerifier(error_code=error_code)
    service = CredentialsService(_settings(), store=store, verifier=verifier)

    result = await service.save(uid, Provider.OPENAI, SecretStr("fake-" + "key-" + "0" * 12))
    assert result.configured is True
    assert result.status == expected_status
    assert result.last_error_code == expected_last_error
    assert result.last_verified_at is not None


@pytest.mark.parametrize(
    ("verifier_code", "expected_http_code"),
    [
        ("provider.timeout", "provider.timeout"),
        ("provider.unavailable", "provider.unavailable"),
        ("provider.rate_limited", "provider.rate_limited"),
        ("provider.bad_response", "provider.bad_response"),
        ("provider.model_unavailable", "provider.bad_response"),
        ("provider.content_blocked", "provider.bad_response"),
    ],
)
async def test_save_inconclusive_errors_leave_key_unverified_and_raise_502(
    verifier_code: str,
    expected_http_code: str,
) -> None:
    uid = uuid4()
    store = _FakeStore()
    verifier = _RecordingVerifier(error_code=verifier_code)
    service = CredentialsService(_settings(), store=store, verifier=verifier)

    with pytest.raises(ApiError) as exc_info:
        await service.save(uid, Provider.OPENAI, SecretStr("fake-" + "key-" + "0" * 12))

    err = exc_info.value
    assert err.status == 502
    assert err.code == expected_http_code
    assert err.message == PROVIDER_VERIFY_UNREACHABLE_SAVE_MESSAGE
    assert err.details == {"key_saved": True}

    statuses = await service.list_status(uid)
    openai_status = next(s for s in statuses if s.provider == Provider.OPENAI)
    assert openai_status.configured is True
    assert openai_status.status == "unverified"
    assert openai_status.last_verified_at is None
    assert openai_status.last_error_code is None


async def test_save_timeout_exceeding_verify_timeout_s_returns_502_provider_timeout() -> None:
    uid = uuid4()
    store = _FakeStore()
    verifier = _RecordingVerifier(delay_s=0.3)
    service = CredentialsService(_settings(verify_timeout_s=0.05), store=store, verifier=verifier)

    with pytest.raises(ApiError) as exc_info:
        await service.save(uid, Provider.OPENAI, SecretStr("fake-" + "slow-" + "0" * 12))

    assert exc_info.value.status == 502
    assert exc_info.value.code == PROVIDER_TIMEOUT
    assert exc_info.value.details == {"key_saved": True}


async def test_get_key_for_job_mark_invalid_and_remove_us2() -> None:
    from app.errors import CREDENTIALS_INVALID, CREDENTIALS_MISSING

    uid = uuid4()
    store = _FakeStore()
    service = CredentialsService(_settings(), store=store, verifier=_RecordingVerifier())

    # Absent key -> 409 credentials.missing
    with pytest.raises(ApiError) as missing_exc:
        await service.get_key_for_job(uid, Provider.OPENAI)
    assert missing_exc.value.status == 409
    assert missing_exc.value.code == CREDENTIALS_MISSING

    # Save valid key -> get_key_for_job returns SecretStr
    valid_key = "fake-" + "valid-" + "0" * 12
    await service.save(uid, Provider.OPENAI, SecretStr(valid_key))
    retrieved = await service.get_key_for_job(uid, Provider.OPENAI)
    assert retrieved.key.get_secret_value() == valid_key
    assert valid_key not in repr(retrieved)

    # mark_invalid -> sets invalid + provider.invalid_credentials; get_key_for_job raises 409
    await service.mark_invalid(uid, Provider.OPENAI, retrieved.revision)
    statuses = await service.list_status(uid)
    openai_status = next(s for s in statuses if s.provider == Provider.OPENAI)
    assert openai_status.status == "invalid"
    assert openai_status.last_error_code == PROVIDER_INVALID_CREDENTIALS

    with pytest.raises(ApiError) as invalid_exc:
        await service.get_key_for_job(uid, Provider.OPENAI)
    assert invalid_exc.value.status == 409
    assert invalid_exc.value.code == CREDENTIALS_INVALID

    # After remove -> get_key_for_job raises 409 credentials.missing
    await service.remove(uid, Provider.OPENAI)
    with pytest.raises(ApiError) as after_del_exc:
        await service.get_key_for_job(uid, Provider.OPENAI)
    assert after_del_exc.value.status == 409
    assert after_del_exc.value.code == CREDENTIALS_MISSING


async def test_get_verifier_delegates_to_provider_adapter_and_maps_provider_error() -> None:
    from app.providers import ProviderError, close_http_client, open_http_client
    from app.services.credentials.verifier import get_verifier

    verifier = get_verifier(_settings(fake_providers=True))
    await verifier.verify(Provider.OPENAI, SecretStr("fake-" + "valid-" + "0" * 12))

    with pytest.raises(VerificationFailed) as bad_exc:
        await verifier.verify(Provider.OPENAI, SecretStr("fake-" + "invalid-" + "0" * 10))
    assert bad_exc.value.code == PROVIDER_INVALID_CREDENTIALS

    # Verify adapter ProviderError maps to VerificationFailed(err.code) when fake_providers=False
    class _UnavailableAdapter:
        provider = Provider.OPENAI

        async def verify_credentials(self, key: SecretStr, *, timeout_s: float) -> None:
            _ = (key, timeout_s)
            raise ProviderError("provider.unavailable", detail="503 from upstream")

    await open_http_client()
    try:
        from app.services.credentials import verifier as verifier_mod

        orig_get_adapter = verifier_mod.get_adapter
        verifier_mod.get_adapter = lambda p, *, settings=None: _UnavailableAdapter()  # type: ignore[assignment]
        try:
            real_verifier = get_verifier(_settings(fake_providers=False))
            with pytest.raises(VerificationFailed) as err_exc:
                await real_verifier.verify(Provider.OPENAI, SecretStr("sk-" + "a" * 24))
            assert err_exc.value.code == "provider.unavailable"
        finally:
            verifier_mod.get_adapter = orig_get_adapter
    finally:
        await close_http_client()


async def test_live_mode_uses_provider_adapter_and_reports_unavailable_on_503() -> None:
    """With FAKE_PROVIDERS=false, listing still works and saving calls the real adapter."""
    import httpx
    import respx

    from app.providers import close_http_client, open_http_client

    store = _FakeStore()
    service = CredentialsService(_settings(fake_providers=False), store=store)
    user_id = uuid4()

    items = await service.list_status(user_id)
    assert [item.configured for item in items] == [False, False]

    await open_http_client()
    try:
        with respx.mock() as mock:
            mock.get("https://api.openai.com/v1/models").mock(
                return_value=httpx.Response(503, text="upstream down")
            )
            with pytest.raises(ApiError) as excinfo:
                await service.save(user_id, Provider.OPENAI, SecretStr("sk-" + "a" * 40))
    finally:
        await close_http_client()

    assert excinfo.value.status == 502
    assert excinfo.value.code == "provider.unavailable"
    assert excinfo.value.details == {"key_saved": True}
    stored = next(i for i in await service.list_status(user_id) if i.provider == Provider.OPENAI)
    assert stored.configured is True
    assert stored.status == "unverified"


async def test_slow_check_of_replaced_key_never_overwrites_the_replacement() -> None:
    """A verification result is written only for the revision it checked."""
    uid = uuid4()
    store = _FakeStore()
    slow_valid = CredentialsService(
        _settings(), store=store, verifier=_RecordingVerifier(delay_s=0.2)
    )
    fast_invalid = CredentialsService(
        _settings(),
        store=store,
        verifier=_RecordingVerifier(error_code=PROVIDER_INVALID_CREDENTIALS),
    )
    old_key = "fake-" + "valid-" + "0" * 12 + "1"
    new_key = "fake-" + "valid-" + "0" * 12 + "2"

    async def replace_meanwhile() -> CredentialStatus:
        await asyncio.sleep(0.05)
        return await fast_invalid.save(uid, Provider.OPENAI, SecretStr(new_key))

    old_result, new_result = await asyncio.gather(
        slow_valid.save(uid, Provider.OPENAI, SecretStr(old_key)), replace_meanwhile()
    )

    # The old request reports the decision about the key it checked...
    assert old_result.status == "valid"
    assert old_result.key_hint == "…0001"
    # ...but the stored state belongs to the replacement.
    assert new_result.status == "invalid"
    stored = next(i for i in await slow_valid.list_status(uid) if i.provider == Provider.OPENAI)
    assert stored.status == "invalid"
    assert stored.key_hint == "…0002"


async def test_mark_invalid_for_a_replaced_revision_leaves_the_new_key_alone() -> None:
    uid = uuid4()
    store = _FakeStore()
    service = CredentialsService(_settings(), store=store, verifier=_RecordingVerifier())
    await service.save(uid, Provider.OPENAI, SecretStr("fake-" + "valid-" + "0" * 12))
    job_key = await service.get_key_for_job(uid, Provider.OPENAI)

    await service.save(uid, Provider.OPENAI, SecretStr("fake-" + "valid-" + "1" * 12))
    await service.mark_invalid(uid, Provider.OPENAI, job_key.revision)

    stored = next(i for i in await service.list_status(uid) if i.provider == Provider.OPENAI)
    assert stored.status == "valid"


async def test_late_older_check_never_overwrites_a_newer_result_for_the_same_key() -> None:
    """Two rechecks of one key revision: the one that started later keeps its result."""
    uid = uuid4()
    store = _FakeStore()
    key = SecretStr("fake-" + "valid-" + "0" * 12)
    await CredentialsService(_settings(), store=store, verifier=_RecordingVerifier()).save(
        uid, Provider.OPENAI, key
    )
    slow_accepts = CredentialsService(
        _settings(), store=store, verifier=_RecordingVerifier(delay_s=0.2)
    )
    fast_rejects = CredentialsService(
        _settings(),
        store=store,
        verifier=_RecordingVerifier(error_code=PROVIDER_INVALID_CREDENTIALS),
    )

    async def reject_meanwhile() -> CredentialStatus:
        await asyncio.sleep(0.05)
        return await fast_rejects.verify(uid, Provider.OPENAI)

    old_result, new_result = await asyncio.gather(
        slow_accepts.verify(uid, Provider.OPENAI), reject_meanwhile()
    )

    # The slow check reports its own decision, but the newer rejection is what's stored.
    assert old_result.status == "valid"
    assert new_result.status == "invalid"
    stored = next(i for i in await store.list(uid) if i.provider == Provider.OPENAI)
    assert stored.status == "invalid"


async def test_key_checks_over_the_limit_are_refused_before_the_provider_is_called() -> None:
    uid = uuid4()
    store = _FakeStore()
    verifier = _RecordingVerifier()
    service = CredentialsService(_settings(), store=store, verifier=verifier)
    store.wait_s = 42

    for call in (
        service.save(uid, Provider.OPENAI, SecretStr("fake-" + "key-" + "0" * 12)),
        service.verify(uid, Provider.OPENAI),
    ):
        with pytest.raises(ApiError) as exc_info:
            await call
        assert exc_info.value.status == 429
        assert exc_info.value.code == "rate_limited.per_minute"
        assert exc_info.value.headers == {"Retry-After": "42"}
    assert verifier.calls == []
    assert store.secrets == {}
