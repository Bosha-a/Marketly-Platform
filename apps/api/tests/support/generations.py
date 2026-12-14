"""Shared integration and unit helpers for generation tests (T017, T018)."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
from fastapi import FastAPI
from pydantic import SecretStr

from app.config import Settings
from app.providers import get_adapter
from app.providers.base import (
    CaptionRequest,
    CaptionResult,
    ImageRequest,
    ImageResult,
    ProviderAdapter,
)
from app.schemas.credentials import Provider

TERMINAL_STATUSES = frozenset({"succeeded", "partially_succeeded", "failed", "canceled"})


async def wait_terminal(
    api: httpx.AsyncClient,
    token: str,
    generation_id: str,
    *,
    timeout_s: float = 30.0,
    poll_interval_s: float = 0.05,
) -> dict[str, Any]:
    """Poll ``GET /api/v1/generations/{id}`` until a terminal status or timeout."""
    deadline = time.monotonic() + timeout_s
    headers = {"Authorization": f"Bearer {token}"}
    last_body: dict[str, Any] | None = None
    while time.monotonic() < deadline:
        resp = await api.get(f"/api/v1/generations/{generation_id}", headers=headers)
        assert resp.status_code == 200, f"poll failed: {resp.status_code} {resp.text}"
        body = resp.json()
        last_body = body
        if body["status"] in TERMINAL_STATUSES:
            return body
        await asyncio.sleep(poll_interval_s)
    raise TimeoutError(
        f"Generation {generation_id} did not reach terminal status within {timeout_s}s; "
        f"last={last_body}"
    )


@dataclass
class RecordedCall:
    """Single provider adapter invocation captured by ``RecordingAdapter``."""

    provider: Provider
    method: str
    model_id: str | None
    aspect_ratio: str | None = None
    size: tuple[int, int] | None = None


@dataclass
class RecorderState:
    """Shared call log and optional hooks for a ``RecordingAdapter`` factory."""

    calls: list[RecordedCall] = field(default_factory=list)
    on_caption: Callable[[CaptionRequest], Any] | None = None
    on_image: Callable[[ImageRequest], Any] | None = None


class RecordingAdapter:
    """Transparent ``ProviderAdapter`` wrapper that logs every call and awaits optional hooks."""

    def __init__(self, inner: ProviderAdapter, state: RecorderState) -> None:
        self._inner = inner
        self._state = state
        self.provider = inner.provider

    async def verify_credentials(self, key: SecretStr, *, timeout_s: float) -> None:
        self._state.calls.append(RecordedCall(self.provider, "verify_credentials", None))
        await self._inner.verify_credentials(key, timeout_s=timeout_s)

    async def generate_caption(
        self,
        key: SecretStr,
        req: CaptionRequest,
        *,
        timeout_s: float,
    ) -> CaptionResult:
        self._state.calls.append(RecordedCall(self.provider, "generate_caption", req.model_id))
        if self._state.on_caption is not None:
            hook_res = self._state.on_caption(req)
            if asyncio.iscoroutine(hook_res):
                await hook_res
        return await self._inner.generate_caption(key, req, timeout_s=timeout_s)

    async def generate_image(
        self,
        key: SecretStr,
        req: ImageRequest,
        *,
        timeout_s: float,
    ) -> ImageResult:
        self._state.calls.append(
            RecordedCall(
                self.provider,
                "generate_image",
                req.model_id,
                aspect_ratio=req.aspect_ratio,
                size=req.size,
            )
        )
        if self._state.on_image is not None:
            hook_res = self._state.on_image(req)
            if asyncio.iscoroutine(hook_res):
                await hook_res
        return await self._inner.generate_image(key, req, timeout_s=timeout_s)


def install_recording_adapter(
    app: FastAPI,
    *,
    state: RecorderState | None = None,
) -> RecorderState:
    """Install a recording ``adapter_factory`` on ``app.state`` and return its log state."""
    resolved_state = state if state is not None else RecorderState()

    def _factory(provider: Provider, *, settings: Settings | None = None) -> ProviderAdapter:
        inner = get_adapter(provider, settings=settings)
        return RecordingAdapter(inner, resolved_state)

    app.state.adapter_factory = _factory
    return resolved_state
