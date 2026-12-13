"""Shared provider HTTP client lifecycle and adapter registry."""

from __future__ import annotations

import asyncio

import httpx

from app.config import Settings, get_settings
from app.providers.base import ProviderAdapter
from app.providers.catalog import CatalogError, ModelEntry, ModelRegistry, Selection, get_registry
from app.providers.errors import (
    ProviderError,
    ProviderErrorCode,
    error_body,
    to_api_error,
)
from app.providers.fake import FakeAdapter
from app.providers.gemini import GeminiAdapter
from app.providers.openai import OpenAIAdapter
from app.providers.retry import call_with_retry
from app.schemas.credentials import Provider

_http_client: httpx.AsyncClient | None = None
_client_loop: asyncio.AbstractEventLoop | None = None


async def open_http_client() -> httpx.AsyncClient:
    """Initialize the process-wide provider HTTP client during application startup."""
    global _http_client, _client_loop
    running = asyncio.get_running_loop()
    if _http_client is not None and not _http_client.is_closed and _client_loop is running:
        return _http_client
    _http_client = httpx.AsyncClient(follow_redirects=False)
    _client_loop = running
    return _http_client


async def close_http_client() -> None:
    """Close the shared provider HTTP client during application shutdown."""
    global _http_client, _client_loop
    client = _http_client
    client_loop = _client_loop
    _http_client = None
    _client_loop = None
    if client is None or client.is_closed:
        return
    try:
        running = asyncio.get_running_loop()
    except RuntimeError:
        running = None
    if client_loop is not None and not client_loop.is_closed() and client_loop is running:
        await client.aclose()


def get_http_client() -> httpx.AsyncClient:
    """Return the active shared HTTP client, raising RuntimeError if uninitialized."""
    if _http_client is None or _http_client.is_closed:
        raise RuntimeError("Provider HTTP client is not open; call open_http_client() first.")
    return _http_client


def get_adapter(provider: Provider, *, settings: Settings | None = None) -> ProviderAdapter:
    """Return the configured ``ProviderAdapter`` for ``provider``."""
    resolved = settings if settings is not None else get_settings()
    if resolved.fake_providers:
        return FakeAdapter(provider)
    client = get_http_client()
    if provider == Provider.GEMINI:
        return GeminiAdapter(client)
    return OpenAIAdapter(client)


__all__ = [
    "CatalogError",
    "ModelEntry",
    "ModelRegistry",
    "ProviderAdapter",
    "ProviderError",
    "ProviderErrorCode",
    "Selection",
    "call_with_retry",
    "close_http_client",
    "error_body",
    "get_adapter",
    "get_http_client",
    "get_registry",
    "open_http_client",
    "to_api_error",
]
