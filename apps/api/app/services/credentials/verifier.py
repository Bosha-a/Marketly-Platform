"""Provider key verification backed by Feature 006 adapters."""

from __future__ import annotations

from typing import Protocol

from pydantic import SecretStr

from app.config import Settings
from app.providers import ProviderError, get_adapter
from app.schemas.credentials import Provider


class VerificationFailed(Exception):
    """Typed failure raised when a provider rejects or fails key verification."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class Verifier(Protocol):
    """Abstract verification interface used by ``CredentialsService``."""

    async def verify(self, provider: Provider, key: SecretStr) -> None:
        """Verify ``key`` against ``provider`` or raise ``VerificationFailed``."""
        ...


class AdapterVerifier:
    """``Verifier`` implementation delegating to Feature 006 ``ProviderAdapter``."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def verify(self, provider: Provider, key: SecretStr) -> None:
        adapter = get_adapter(provider, settings=self._settings)
        mapped_code: str | None = None
        try:
            await adapter.verify_credentials(key, timeout_s=self._settings.verify_timeout_s)
        except ProviderError as err:
            mapped_code = err.code
        if mapped_code is not None:
            raise VerificationFailed(mapped_code)


def get_verifier(settings: Settings) -> Verifier:
    """Return the adapter-backed key verifier for the configured environment."""
    return AdapterVerifier(settings)


__all__ = [
    "AdapterVerifier",
    "VerificationFailed",
    "Verifier",
    "get_verifier",
]
