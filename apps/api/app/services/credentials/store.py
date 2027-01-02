"""Vault-backed credential persistence over a transaction-scoped service_role pool."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, cast
from uuid import UUID
from weakref import WeakKeyDictionary

import asyncpg  # type: ignore[import-untyped]
from pydantic import SecretStr

from app.config import Settings
from app.schemas.credentials import CredentialStatus, Provider
from app.security.service_role import get_service_pg

CredentialState = Literal["unverified", "valid", "invalid"]


@dataclass(frozen=True, slots=True)
class StoredKey:
    """A decrypted key read in one snapshot together with its revision and status."""

    key: SecretStr
    revision: UUID
    key_hint: str
    status: CredentialState

    def __repr__(self) -> str:  # never show the key, even in tracebacks
        return f"StoredKey(revision={self.revision}, status={self.status})"


def _to_status(row: Any) -> CredentialStatus:
    return CredentialStatus(
        provider=Provider(str(row["provider"])),
        configured=True,
        key_hint=str(row["key_hint"]),
        status=cast(CredentialState, str(row["status"])),
        last_verified_at=cast(datetime | None, row["last_verified_at"]),
        last_error_code=cast(str | None, row["last_error_code"]),
    )


_pool: asyncpg.Pool | None = None
_pool_loop: asyncio.AbstractEventLoop | None = None
_loop_locks: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = WeakKeyDictionary()


def _get_lock(loop: asyncio.AbstractEventLoop) -> asyncio.Lock:
    lock = _loop_locks.get(loop)
    if lock is None:
        lock = asyncio.Lock()
        _loop_locks[loop] = lock
    return lock


async def get_pool(settings: Settings) -> asyncpg.Pool:
    """Return the shared asyncpg pool for the active event loop, creating it lazily."""
    global _pool, _pool_loop
    loop = asyncio.get_running_loop()
    if _pool is not None and _pool_loop is loop:
        return _pool

    async with _get_lock(loop):
        if _pool is not None and _pool_loop is loop:
            return _pool
        if _pool is not None and _pool_loop is not None and not _pool_loop.is_closed():
            await _pool.close()
        _pool = await get_service_pg(settings)
        _pool_loop = loop
        return _pool


async def close_pool() -> None:
    """Close the shared credential asyncpg pool if active on the current loop."""
    global _pool, _pool_loop
    pool = _pool
    pool_loop = _pool_loop
    _pool = None
    _pool_loop = None
    if pool is None:
        return
    try:
        running = asyncio.get_running_loop()
    except RuntimeError:
        running = None
    if pool_loop is not None and not pool_loop.is_closed() and pool_loop is running:
        await pool.close()


class CredentialStore:
    """Privileged Vault store wrapping ``private.*`` PostgreSQL functions."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def admit_check(self, user_id: UUID) -> int:
        """Count one key check. Returns 0 when allowed, else the seconds to wait."""
        pool = await get_pool(self._settings)
        async with pool.acquire() as conn, conn.transaction():
            await conn.execute("set local role service_role")
            wait_s = await conn.fetchval("select private.admit_credential_check($1)", user_id)
        return int(wait_s)

    async def save(
        self,
        user_id: UUID,
        provider: Provider,
        key: SecretStr,
        key_hint: str,
    ) -> UUID:
        """Create or replace a user's key, reset it to unverified; return the new revision."""
        pool = await get_pool(self._settings)
        async with pool.acquire() as conn, conn.transaction():
            await conn.execute("set local role service_role")
            revision = await conn.fetchval(
                "select private.store_provider_key($1, $2, $3, $4)",
                user_id,
                provider.value,
                key.get_secret_value(),
                key_hint,
            )
        return UUID(str(revision))

    async def read(self, user_id: UUID, provider: Provider) -> StoredKey | None:
        """Read a user's key with its revision, hint and status, or ``None`` if absent."""
        pool = await get_pool(self._settings)
        async with pool.acquire() as conn, conn.transaction():
            await conn.execute("set local role service_role")
            row = await conn.fetchrow(
                "select api_key, key_revision, key_hint, status "
                "from private.read_provider_key($1, $2)",
                user_id,
                provider.value,
            )
        if row is None:
            return None
        return StoredKey(
            key=SecretStr(str(row["api_key"])),
            revision=UUID(str(row["key_revision"])),
            key_hint=str(row["key_hint"]),
            status=cast(CredentialState, str(row["status"])),
        )

    async def delete(self, user_id: UUID, provider: Provider) -> bool:
        """Delete a user's provider credential row and trigger Vault secret removal."""
        pool = await get_pool(self._settings)
        async with pool.acquire() as conn, conn.transaction():
            await conn.execute("set local role service_role")
            deleted = await conn.fetchval(
                "select private.delete_provider_key($1, $2)",
                user_id,
                provider.value,
            )
        return bool(deleted)

    async def set_status(
        self,
        user_id: UUID,
        provider: Provider,
        revision: UUID,
        status: CredentialState,
        error_code: str | None,
        verified: bool,
        checked_at: datetime,
    ) -> CredentialStatus | None:
        """Record a result for ``revision`` only.

        Returns ``None`` when the revision was replaced or removed, or when a check that
        started after ``checked_at`` has already recorded its result.
        """
        pool = await get_pool(self._settings)
        async with pool.acquire() as conn, conn.transaction():
            await conn.execute("set local role service_role")
            row = await conn.fetchrow(
                "select provider, key_hint, status, last_verified_at, last_error_code "
                "from private.set_credential_status($1, $2, $3, $4, $5, $6, $7)",
                user_id,
                provider.value,
                revision,
                status,
                error_code,
                verified,
                checked_at,
            )
        return None if row is None else _to_status(row)

    async def list(self, user_id: UUID) -> list[CredentialStatus]:
        """List configured credential metadata rows owned by ``user_id``."""
        pool = await get_pool(self._settings)
        async with pool.acquire() as conn, conn.transaction():
            await conn.execute("set local role service_role")
            rows: list[Any] = await conn.fetch(
                "select provider, key_hint, status, last_verified_at, last_error_code "
                "from private.list_credentials($1)",
                user_id,
            )
        return [_to_status(row) for row in rows]
