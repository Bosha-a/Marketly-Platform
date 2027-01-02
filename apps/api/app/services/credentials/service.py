"""Business logic for storing, verifying, and checking user provider API keys."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID

from pydantic import SecretStr

from app.config import Settings
from app.errors import (
    CREDENTIALS_INVALID,
    CREDENTIALS_MESSAGES,
    CREDENTIALS_MISSING,
    CREDENTIALS_NOT_FOUND,
    PROVIDER_BAD_RESPONSE,
    PROVIDER_INVALID_CREDENTIALS,
    PROVIDER_QUOTA_EXCEEDED,
    PROVIDER_RATE_LIMITED,
    PROVIDER_TIMEOUT,
    PROVIDER_UNAVAILABLE,
    PROVIDER_VERIFY_UNREACHABLE_RECHECK_MESSAGE,
    PROVIDER_VERIFY_UNREACHABLE_SAVE_MESSAGE,
    RATE_LIMITED_PER_MINUTE,
    ApiError,
)
from app.logging import register_secret
from app.schemas.credentials import CredentialStatus, Provider
from app.services.credentials.formats import check_format, key_hint
from app.services.credentials.store import CredentialState, CredentialStore, StoredKey
from app.services.credentials.verifier import VerificationFailed, Verifier, get_verifier

logger = logging.getLogger(__name__)

_TRANSIENT_PROVIDER_CODES = frozenset(
    {
        PROVIDER_TIMEOUT,
        PROVIDER_UNAVAILABLE,
        PROVIDER_RATE_LIMITED,
        PROVIDER_BAD_RESPONSE,
    }
)


class CredentialStoreProtocol(Protocol):
    """Persistence contract satisfied by ``CredentialStore`` and unit fakes."""

    async def admit_check(self, user_id: UUID) -> int: ...

    async def save(
        self,
        user_id: UUID,
        provider: Provider,
        key: SecretStr,
        key_hint: str,
    ) -> UUID: ...

    async def read(self, user_id: UUID, provider: Provider) -> StoredKey | None: ...

    async def delete(self, user_id: UUID, provider: Provider) -> bool: ...

    async def set_status(
        self,
        user_id: UUID,
        provider: Provider,
        revision: UUID,
        status: CredentialState,
        error_code: str | None,
        verified: bool,
        checked_at: datetime,
    ) -> CredentialStatus | None: ...

    async def list(self, user_id: UUID) -> list[CredentialStatus]: ...


def _unconfigured_status(provider: Provider) -> CredentialStatus:
    return CredentialStatus(
        provider=provider,
        configured=False,
        key_hint=None,
        status=None,
        last_verified_at=None,
        last_error_code=None,
    )


class CredentialsService:
    """User-scoped orchestrator for Vault key storage and provider verification."""

    def __init__(
        self,
        settings: Settings,
        *,
        store: CredentialStoreProtocol | None = None,
        verifier: Verifier | None = None,
    ) -> None:
        self._settings = settings
        self._store: CredentialStoreProtocol = (
            store if store is not None else CredentialStore(settings)
        )
        self._verifier: Verifier = verifier if verifier is not None else get_verifier(settings)

    async def list_status(self, user_id: UUID) -> list[CredentialStatus]:
        """Return status for every supported provider in enum order."""
        configured = {row.provider: row for row in await self._store.list(user_id)}
        return [configured.get(provider) or _unconfigured_status(provider) for provider in Provider]

    async def save(
        self,
        user_id: UUID,
        provider: Provider,
        key: SecretStr,
    ) -> CredentialStatus:
        """Register secret, validate format, store in Vault, and verify with provider."""
        register_secret(key.get_secret_value())
        trimmed = check_format(provider, key, allow_fake=self._settings.fake_providers)
        register_secret(trimmed.get_secret_value())

        await self._require_check_allowed(user_id)
        hint = key_hint(trimmed)
        revision = await self._store.save(user_id, provider, trimmed, hint)
        return await self._verify_and_record(
            user_id, provider, trimmed, revision, hint, on_save=True
        )

    async def verify(self, user_id: UUID, provider: Provider) -> CredentialStatus:
        """Re-verify an already stored provider key and return its updated status."""
        await self._require_check_allowed(user_id)
        stored = await self._store.read(user_id, provider)
        if stored is None:
            raise ApiError(
                status=409,
                code=CREDENTIALS_MISSING,
                message=CREDENTIALS_MESSAGES[CREDENTIALS_MISSING],
            )
        register_secret(stored.key.get_secret_value())
        return await self._verify_and_record(
            user_id, provider, stored.key, stored.revision, stored.key_hint, on_save=False
        )

    async def _require_check_allowed(self, user_id: UUID) -> None:
        """Raise 429 after 10 key checks in a minute: each one calls the provider."""
        wait_s = await self._store.admit_check(user_id)
        if wait_s > 0:
            raise ApiError(
                status=429,
                code=RATE_LIMITED_PER_MINUTE,
                message=f"Too many key checks. Try again in {wait_s} seconds.",
                details={"retry_after_s": wait_s},
                headers={"Retry-After": str(wait_s)},
            )

    async def remove(self, user_id: UUID, provider: Provider) -> None:
        """Delete a stored provider key and its Vault secret, or raise 404 if absent."""
        deleted = await self._store.delete(user_id, provider)
        if not deleted:
            raise ApiError(
                status=404,
                code=CREDENTIALS_NOT_FOUND,
                message=CREDENTIALS_MESSAGES[CREDENTIALS_NOT_FOUND],
            )

    async def get_key_for_job(self, user_id: UUID, provider: Provider) -> StoredKey:
        """Return a usable key with its revision for generation jobs.

        The key, its status and its revision come from one read, so a replacement can't
        slip between the status check and the decryption. Pass ``revision`` back to
        ``mark_invalid`` if the provider rejects the key.
        """
        stored = await self._store.read(user_id, provider)
        if stored is None:
            raise ApiError(
                status=409,
                code=CREDENTIALS_MISSING,
                message=CREDENTIALS_MESSAGES[CREDENTIALS_MISSING],
            )
        if stored.status == "invalid":
            raise ApiError(
                status=409,
                code=CREDENTIALS_INVALID,
                message=CREDENTIALS_MESSAGES[CREDENTIALS_INVALID],
            )
        register_secret(stored.key.get_secret_value())
        return stored

    async def mark_invalid(
        self,
        user_id: UUID,
        provider: Provider,
        revision: UUID,
        checked_at: datetime | None = None,
    ) -> None:
        """Mark the key revision a job used as invalid; a replaced key is left alone.

        Pass ``checked_at``, the time the job's provider call started, so a recheck that
        started later keeps its result.
        """
        await self._store.set_status(
            user_id,
            provider,
            revision,
            "invalid",
            PROVIDER_INVALID_CREDENTIALS,
            False,
            checked_at if checked_at is not None else datetime.now(UTC),
        )

    async def _verify_and_record(
        self,
        user_id: UUID,
        provider: Provider,
        key: SecretStr,
        revision: UUID,
        hint: str,
        *,
        on_save: bool,
    ) -> CredentialStatus:
        unreachable_msg = (
            PROVIDER_VERIFY_UNREACHABLE_SAVE_MESSAGE
            if on_save
            else PROVIDER_VERIFY_UNREACHABLE_RECHECK_MESSAGE
        )
        unreachable_details: dict[str, object] = {"key_saved": True} if on_save else {}
        # Results are ordered by when their check started, so a slow older check can't
        # overwrite a newer result for the same key revision.
        checked_at = datetime.now(UTC)

        try:
            async with asyncio.timeout(self._settings.verify_timeout_s):
                await self._verifier.verify(provider, key)
        except TimeoutError as exc:
            logger.warning(
                "credential_verification_failed provider=%s code=%s",
                provider.value,
                PROVIDER_TIMEOUT,
            )
            raise ApiError(
                status=502,
                code=PROVIDER_TIMEOUT,
                message=unreachable_msg,
                details=unreachable_details,
            ) from exc
        except VerificationFailed as exc:
            logger.warning(
                "credential_verification_failed provider=%s code=%s",
                provider.value,
                exc.code,
            )
            if exc.code == PROVIDER_INVALID_CREDENTIALS:
                return await self._record(
                    user_id,
                    provider,
                    revision,
                    hint,
                    "invalid",
                    PROVIDER_INVALID_CREDENTIALS,
                    checked_at,
                )
            if exc.code == PROVIDER_QUOTA_EXCEEDED:
                return await self._record(
                    user_id, provider, revision, hint, "valid", PROVIDER_QUOTA_EXCEEDED, checked_at
                )

            mapped_code = (
                exc.code if exc.code in _TRANSIENT_PROVIDER_CODES else PROVIDER_BAD_RESPONSE
            )
            raise ApiError(
                status=502,
                code=mapped_code,
                message=unreachable_msg,
                details=unreachable_details,
            ) from exc

        return await self._record(user_id, provider, revision, hint, "valid", None, checked_at)

    async def _record(
        self,
        user_id: UUID,
        provider: Provider,
        revision: UUID,
        hint: str,
        status: CredentialState,
        error_code: str | None,
        checked_at: datetime,
    ) -> CredentialStatus:
        """Write the result for the checked revision and describe that decision."""
        written = await self._store.set_status(
            user_id, provider, revision, status, error_code, True, checked_at
        )
        if written is not None:
            return written
        # The key was replaced or removed while it was being checked, or a later-started
        # check already recorded its result. This result is not stored; report the
        # decision for the key this request checked, never a successor's state.
        logger.info("credential_verification_superseded provider=%s", provider.value)
        return CredentialStatus(
            provider=provider,
            configured=True,
            key_hint=hint,
            status=status,
            last_verified_at=datetime.now(UTC),
            last_error_code=error_code,
        )
