"""Deterministic simulated provider adapter for local runs and automated tests (R10)."""

from __future__ import annotations

import asyncio
import struct
import zlib
from collections.abc import Awaitable, Callable
from functools import lru_cache

from pydantic import SecretStr

from app.errors import (
    PROVIDER_INVALID_CREDENTIALS,
    PROVIDER_QUOTA_EXCEEDED,
    PROVIDER_UNAVAILABLE,
)
from app.logging import register_secret
from app.providers.base import CaptionRequest, CaptionResult, ImageRequest, ImageResult, Usage
from app.providers.errors import ProviderError
from app.schemas.credentials import Provider


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    body = chunk_type + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)


@lru_cache(maxsize=1)
def _build_solid_png_1024() -> bytes:
    width = 1024
    height = 1024
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    row = b"\x00" + (b"\x22\x88\xee" * width)
    idat = zlib.compress(row * height, level=6)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


class FakeAdapter:
    """Simulated provider adapter keyed by API-key prefix."""

    def __init__(
        self,
        provider: Provider,
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.provider = provider
        self._sleep = sleep

    async def verify_credentials(self, key: SecretStr, *, timeout_s: float) -> None:
        _ = timeout_s
        await self._check_prefix(key)

    async def generate_caption(
        self,
        key: SecretStr,
        req: CaptionRequest,
        *,
        timeout_s: float,
    ) -> CaptionResult:
        _ = timeout_s
        await self._check_prefix(key)
        text = f"[{self.provider.value}:{req.model_id}] Simulated social post caption."
        return CaptionResult(
            text=text[: req.max_output_chars],
            usage=Usage(input_tokens=16, output_tokens=24),
        )

    async def generate_image(
        self,
        key: SecretStr,
        req: ImageRequest,
        *,
        timeout_s: float,
    ) -> ImageResult:
        _ = (req, timeout_s)
        raw = await self._check_prefix(key)
        if raw.startswith("fake-image-fails"):
            raise ProviderError(
                PROVIDER_UNAVAILABLE,
                detail="simulated fake image generation failure",
            )
        return ImageResult(
            data=_build_solid_png_1024(),
            mime_type="image/png",
            usage=Usage(input_tokens=16, output_tokens=256),
        )

    async def _check_prefix(self, key: SecretStr) -> str:
        raw = key.get_secret_value()
        register_secret(raw)
        if raw.startswith("fake-invalid"):
            raise ProviderError(PROVIDER_INVALID_CREDENTIALS, detail="simulated invalid key")
        if raw.startswith("fake-quota"):
            raise ProviderError(PROVIDER_QUOTA_EXCEEDED, detail="simulated quota exceeded")
        if raw.startswith("fake-slow"):
            await self._sleep(3.0)
        return raw
