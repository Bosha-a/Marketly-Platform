"""Deterministic simulated provider adapter for local runs and automated tests (R10)."""

from __future__ import annotations

import asyncio
import json
import re
import struct
import zlib
from collections.abc import Awaitable, Callable
from functools import lru_cache
from html import unescape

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

_USER_BRIEF_RE = re.compile(r"<user_brief>(.*?)</user_brief>", re.DOTALL)


def _extract_brief_snippet(user_prompt: str) -> str:
    match = _USER_BRIEF_RE.search(user_prompt)
    raw_brief = unescape(match.group(1)) if match else user_prompt
    words = raw_brief.strip().split()
    snippet = " ".join(words[:10])
    return snippet[:120] if snippet else "Simulated post"


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    body = chunk_type + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)


@lru_cache(maxsize=8)
def _build_solid_png(width: int = 1024, height: int = 1024) -> bytes:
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
        raw = await self._check_prefix(key)
        if raw.startswith("fake-bad-json"):
            return CaptionResult(
                text="This is not valid JSON output from the fake provider.",
                usage=Usage(input_tokens=16, output_tokens=12),
            )
        if raw.startswith("fake-long-caption"):
            long_body = ("marketing " * 450).strip()
            payload = {
                "caption": long_body,
                "hashtags": [
                    "#brand",
                    "#marketing",
                    "#growth",
                    "#launch",
                    "#social",
                    "#design",
                    "#studio",
                    "#posts",
                ],
            }
            return CaptionResult(
                text=json.dumps(payload, ensure_ascii=False),
                usage=Usage(input_tokens=24, output_tokens=900),
            )

        snippet = _extract_brief_snippet(req.user_prompt)
        caption = f"{snippet} [{self.provider.value}:{req.model_id}]"
        payload = {
            "caption": caption,
            "hashtags": ["#brand", "#marketing", "#social", "#launch"],
        }
        encoded = json.dumps(payload, ensure_ascii=False)
        if len(encoded) > req.max_output_chars:
            # Preserve valid JSON when small unit-test max_output_chars values are passed.
            minimal = {"caption": f"[{self.provider.value}]", "hashtags": []}
            encoded = json.dumps(minimal, ensure_ascii=False)[: req.max_output_chars]
        return CaptionResult(
            text=encoded,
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
            data=_build_solid_png(*(req.size or (1024, 1024))),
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
