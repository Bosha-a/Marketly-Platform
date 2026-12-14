"""Provider adapter interface, request/result dataclasses, and image signature checks."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, Protocol, runtime_checkable

from pydantic import SecretStr

from app.schemas.credentials import Provider

AspectRatio = Literal["1:1", "4:5", "1.91:1"]
ImageMimeType = Literal["image/png", "image/jpeg", "image/webp"]

# Model IDs go into a URL path (Gemini) and a request body (OpenAI). Allowing only these
# characters keeps an ID from changing the path or reaching a different endpoint.
_MODEL_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")

_VALID_ASPECT_RATIOS: frozenset[str] = frozenset({"1:1", "4:5", "1.91:1"})
_VALID_IMAGE_MIMES: frozenset[str] = frozenset({"image/png", "image/jpeg", "image/webp"})
_MIN_IMAGE_SIDE = 256
_MAX_IMAGE_SIDE = 4096


def has_valid_image_signature(data: bytes, mime_type: str) -> bool:
    """Return True when ``data`` starts with the magic bytes expected for ``mime_type``."""
    if not data:
        return False
    if mime_type == "image/png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if mime_type == "image/jpeg":
        return data.startswith(b"\xff\xd8\xff")
    if mime_type == "image/webp":
        return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return False


@dataclass(frozen=True, slots=True)
class Usage:
    """Normalized token usage reported by a provider call."""

    input_tokens: int
    output_tokens: int

    def __post_init__(self) -> None:
        if self.input_tokens < 0:
            raise ValueError("Usage.input_tokens must be >= 0")
        if self.output_tokens < 0:
            raise ValueError("Usage.output_tokens must be >= 0")


@dataclass(frozen=True, slots=True)
class CaptionRequest:
    """Provider-agnostic caption generation request (holds no API key)."""

    model_id: str
    system_prompt: str
    user_prompt: str
    max_output_chars: int

    def __post_init__(self) -> None:
        if not _MODEL_ID_PATTERN.fullmatch(self.model_id):
            raise ValueError("CaptionRequest.model_id must be 1..100 of [A-Za-z0-9._-]")
        if not (1 <= len(self.system_prompt) <= 20_000):
            raise ValueError("CaptionRequest.system_prompt must be 1..20000 characters")
        if not (1 <= len(self.user_prompt) <= 20_000):
            raise ValueError("CaptionRequest.user_prompt must be 1..20000 characters")
        if not (1 <= self.max_output_chars <= 5_000):
            raise ValueError("CaptionRequest.max_output_chars must be 1..5000")

    def max_output_tokens(self) -> int:
        """Compute an approximate token ceiling (~chars / 3, rounded up)."""
        return (self.max_output_chars + 2) // 3


@dataclass(frozen=True, slots=True)
class CaptionResult:
    """Normalized caption generation result."""

    text: str
    usage: Usage | None = None

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("CaptionResult.text must be non-empty")


@dataclass(frozen=True, slots=True)
class ImageRequest:
    """Provider-agnostic image generation request (holds no API key)."""

    model_id: str
    prompt: str
    aspect_ratio: AspectRatio
    # Exact (width, height) for models whose catalog entry has ``size_step``; None means the
    # provider is asked for ``aspect_ratio`` only. There is deliberately no field for image
    # bytes, so a brand logo can never be sent to a provider (feature 011, SC-003).
    size: tuple[int, int] | None = None

    def __post_init__(self) -> None:
        if not _MODEL_ID_PATTERN.fullmatch(self.model_id):
            raise ValueError("ImageRequest.model_id must be 1..100 of [A-Za-z0-9._-]")
        if not (1 <= len(self.prompt) <= 20_000):
            raise ValueError("ImageRequest.prompt must be 1..20000 characters")
        if self.aspect_ratio not in _VALID_ASPECT_RATIOS:
            raise ValueError("ImageRequest.aspect_ratio must be '1:1', '4:5', or '1.91:1'")
        if self.size is not None and not all(
            _MIN_IMAGE_SIDE <= side <= _MAX_IMAGE_SIDE for side in self.size
        ):
            raise ValueError(
                f"ImageRequest.size sides must be {_MIN_IMAGE_SIDE}..{_MAX_IMAGE_SIDE} pixels"
            )


@dataclass(frozen=True, slots=True)
class ImageResult:
    """Normalized image generation result with verified leading signature bytes."""

    data: bytes
    mime_type: ImageMimeType
    usage: Usage | None = None

    def __post_init__(self) -> None:
        if self.mime_type not in _VALID_IMAGE_MIMES:
            raise ValueError("ImageResult.mime_type must be image/png, image/jpeg, or image/webp")
        if not has_valid_image_signature(self.data, self.mime_type):
            raise ValueError("ImageResult.data does not match declared mime_type signature")


@runtime_checkable
class ProviderAdapter(Protocol):
    """Modular adapter interface implemented by Gemini, OpenAI, and Fake adapters."""

    provider: Provider

    async def verify_credentials(self, key: SecretStr, *, timeout_s: float) -> None:
        """Verify that ``key`` authenticates with the provider."""
        ...

    async def generate_caption(
        self,
        key: SecretStr,
        req: CaptionRequest,
        *,
        timeout_s: float,
    ) -> CaptionResult:
        """Generate caption text for ``req`` using ``key`` within ``timeout_s``."""
        ...

    async def generate_image(
        self,
        key: SecretStr,
        req: ImageRequest,
        *,
        timeout_s: float,
    ) -> ImageResult:
        """Generate an image for ``req`` using ``key`` within ``timeout_s``."""
        ...
