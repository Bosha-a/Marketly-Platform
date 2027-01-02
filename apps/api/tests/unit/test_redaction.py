"""Tests for log redaction filter and per-request secret registry (AU-AC4, AU-R11, SC-003)."""

from __future__ import annotations

import contextvars
import logging

import pytest

from app.logging import RedactingFilter, install_redaction, redact, register_secret


@pytest.mark.parametrize(
    ("label", "secret"),
    [
        ("bearer", "Bearer eyJabc123.def456.ghi789"),
        ("bearer_lower", "bearer my-secret-token-value"),
        ("jwt", "eyJhbGciOiJFUzI1NiJ9.eyJzdWIiOiIxMjMifQ.sig"),
        # Fake keys are assembled at runtime so the literal never matches the repo's
        # gitleaks rules (secret-scan job); the joined values still match redact()'s patterns.
        ("openai", "sk-" + "proj-" + "ABCDEFGHIJKLMNOPQRST"),
        ("gemini", "AIza" + "SyA" + "1234567890" * 3 + "12"),
        ("gemini_aq", "AQ" + ".Ab8" + "1234567890" * 4),
    ],
)
def test_static_patterns_are_redacted_au_r11_sc_003(label: str, secret: str) -> None:
    """AU-R11, SC-003: Every static secret/token pattern is replaced by [REDACTED]."""
    output = redact(f"failed {label}: {secret} end")
    assert secret not in output
    assert "[REDACTED]" in output


def test_registered_secret_is_scoped_to_current_context_au_r11() -> None:
    """AU-R11: register_secret redacts in the current context only and ignores <8 chars."""

    def _run_in_ctx() -> None:
        register_secret("short7!")
        register_secret("custom-secret-value-1234")
        assert redact("short7!") == "short7!"
        assert redact("leaked custom-secret-value-1234 here") == "leaked [REDACTED] here"

    contextvars.copy_context().run(_run_in_ctx)

    def _fresh_ctx() -> str:
        return redact("leaked custom-secret-value-1234 here")

    assert contextvars.copy_context().run(_fresh_ctx) == "leaked custom-secret-value-1234 here"


def test_redacting_filter_scrubs_exceptions_and_clears_record_fields_au_ac4() -> None:
    """AU-AC4: RedactingFilter scrubs formatted messages/exceptions and clears args/exc_info."""
    # Assembled at runtime so the literal never matches the repo's gitleaks rules.
    jwt_token = ".".join(["eyJhbGciOiJFUzI1NiJ9", "eyJzdWIiOiJ1c2VyIn0", "signature"])
    log_filter = RedactingFilter()

    try:
        raise RuntimeError(f"boom with {jwt_token}")
    except RuntimeError as exc:
        record = logging.LogRecord(
            name="test.logger",
            level=logging.ERROR,
            pathname=__file__,
            lineno=1,
            msg="auth failed for header %s",
            args=(f"Bearer {jwt_token}",),
            exc_info=(type(exc), exc, exc.__traceback__),
        )

    assert log_filter.filter(record) is True
    assert jwt_token not in str(record.msg)
    assert "[REDACTED]" in str(record.msg)
    assert record.args is None
    assert record.exc_info is None
    assert record.exc_text is None


def test_install_redaction_attaches_filter_to_uvicorn_loggers() -> None:
    """AU-R11: install_redaction attaches RedactingFilter idempotently to root and uvicorn."""
    install_redaction()
    install_redaction()

    for logger_name in ("", "uvicorn", "uvicorn.error", "uvicorn.access"):
        target = logging.getLogger(logger_name)
        filters = [f for f in target.filters if isinstance(f, RedactingFilter)]
        assert len(filters) == 1, f"expected single RedactingFilter on {logger_name or 'root'}"


def test_uvicorn_access_records_keep_their_five_args_and_are_redacted_au_r11() -> None:
    """AU-R11: uvicorn's AccessFormatter unpacks exactly five args; the filter must keep
    them (redacted) instead of collapsing the record, or every access log line breaks."""
    from uvicorn.logging import AccessFormatter

    jwt_token = ".".join(["eyJhbGciOiJFUzI1NiJ9", "eyJzdWIiOiJ1c2VyIn0", "signature"])
    record = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg='%s - "%s %s HTTP/%s" %d',
        args=("127.0.0.1:5000", "GET", f"/api/v1/me?t={jwt_token}", "1.1", 200),
        exc_info=None,
    )

    assert RedactingFilter().filter(record) is True
    assert isinstance(record.args, tuple) and len(record.args) == 5

    line = AccessFormatter(fmt="%(client_addr)s %(request_line)s %(status_code)s").format(record)
    assert jwt_token not in line
    assert "[REDACTED]" in line
    assert "GET /api/v1/me?t=" in line


@pytest.mark.anyio
async def test_verification_failed_with_key_detail_logs_only_code_and_redacts_detail(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Edge case: exception detail containing registered key is redacted; service logs code."""
    import contextvars
    from datetime import UTC, datetime
    from uuid import UUID, uuid4

    from pydantic import SecretStr

    from app.config import Settings
    from app.errors import PROVIDER_BAD_RESPONSE, ApiError
    from app.schemas.credentials import CredentialStatus, Provider
    from app.services.credentials.service import CredentialsService
    from app.services.credentials.verifier import VerificationFailed

    secret = "custom-provider-key-" + "0123456789abcdef"

    class _DetailedVerificationFailed(VerificationFailed):
        def __init__(self, code: str, detail: str) -> None:
            super().__init__(code)
            self.detail = detail

        def __str__(self) -> str:
            return f"{self.code}: {self.detail}"

    class _StubStore:
        async def admit_check(self, user_id: UUID) -> int:
            return 0

        async def save(
            self,
            user_id: UUID,
            provider: Provider,
            key: SecretStr,
            key_hint: str,
        ) -> UUID:
            _ = (user_id, provider, key, key_hint)
            return uuid4()

        async def read(self, user_id: UUID, provider: Provider) -> None:
            _ = (user_id, provider)
            return None

        async def delete(self, user_id: UUID, provider: Provider) -> bool:
            _ = (user_id, provider)
            return False

        async def set_status(
            self,
            user_id: UUID,
            provider: Provider,
            revision: UUID,
            status: object,
            error_code: str | None,
            verified: bool,
            checked_at: object,
        ) -> None:
            _ = (user_id, provider, revision, status, error_code, verified, checked_at)

        async def list(self, user_id: UUID) -> list[CredentialStatus]:
            _ = user_id
            return [
                CredentialStatus(
                    provider=Provider.OPENAI,
                    configured=True,
                    key_hint="…cdef",
                    status="unverified",
                    last_verified_at=datetime.now(UTC),
                    last_error_code=None,
                )
            ]

    class _ExplodingVerifier:
        async def verify(self, provider: Provider, key: SecretStr) -> None:
            _ = provider
            raise _DetailedVerificationFailed(
                PROVIDER_BAD_RESPONSE,
                f"upstream rejected key={key.get_secret_value()}",
            )

    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="development",
        supabase_url="http://127.0.0.1:54321",  # type: ignore[arg-type]
        supabase_anon_key="anon-key",  # type: ignore[arg-type]
        supabase_service_role_key="service-role-key",  # type: ignore[arg-type]
        database_url="postgresql://postgres:postgres@127.0.0.1:54322/postgres",  # type: ignore[arg-type]
        cors_origins=["http://localhost:3000"],
        fake_providers=True,
    )

    def _check_log_filter() -> None:
        register_secret(secret)
        exc = _DetailedVerificationFailed(
            PROVIDER_BAD_RESPONSE,
            f"upstream rejected key={secret}",
        )
        record = logging.LogRecord(
            name="test.verifier",
            level=logging.ERROR,
            pathname=__file__,
            lineno=1,
            msg="verification boom: %s",
            args=(str(exc),),
            exc_info=None,
        )
        assert RedactingFilter().filter(record) is True
        assert secret not in str(record.msg)
        assert "[REDACTED]" in str(record.msg)

    contextvars.copy_context().run(_check_log_filter)

    caplog.set_level(logging.WARNING)

    async def _run_service() -> None:
        service = CredentialsService(
            settings,
            store=_StubStore(),  # type: ignore[arg-type]
            verifier=_ExplodingVerifier(),
        )
        with pytest.raises(ApiError) as exc_info:
            await service.save(
                uuid4(),
                Provider.OPENAI,
                SecretStr("fake-key-" + "0" * 16 + secret),
            )
        assert exc_info.value.code == PROVIDER_BAD_RESPONSE

    await contextvars.copy_context().run(_run_service)
    assert PROVIDER_BAD_RESPONSE in caplog.text
    assert secret not in caplog.text
    assert "upstream rejected" not in caplog.text
