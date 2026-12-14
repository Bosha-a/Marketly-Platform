"""OpenAI HTTP adapter implementing ``ProviderAdapter``."""

from __future__ import annotations

import base64
import binascii
from typing import Any

import httpx
from pydantic import SecretStr

from app.errors import (
    PROVIDER_BAD_RESPONSE,
    PROVIDER_CONTENT_BLOCKED,
    PROVIDER_INVALID_CREDENTIALS,
    PROVIDER_MODEL_UNAVAILABLE,
    PROVIDER_QUOTA_EXCEEDED,
    PROVIDER_RATE_LIMITED,
    PROVIDER_TIMEOUT,
    PROVIDER_UNAVAILABLE,
)
from app.logging import register_secret
from app.providers.base import (
    AspectRatio,
    CaptionRequest,
    CaptionResult,
    ImageRequest,
    ImageResult,
    Usage,
    has_valid_image_signature,
)
from app.providers.errors import ORG_VERIFICATION_DETAIL_CODE, ProviderError
from app.schemas.credentials import Provider

_OPENAI_BASE_URL = "https://api.openai.com/v1"

_IMAGE_SIZE_MAP: dict[AspectRatio, str] = {
    "1:1": "1024x1024",
    "4:5": "1024x1536",
    "1.91:1": "1536x1024",
}

# The Responses API rejects ``max_output_tokens`` below 16.
_MIN_OUTPUT_TOKENS = 16

_BLOCKED_CODES: frozenset[str] = frozenset({"content_policy_violation", "moderation_blocked"})


def _parse_retry_after(response: httpx.Response) -> float | None:
    raw = response.headers.get("Retry-After")
    if raw is None:
        return None
    try:
        val = float(raw.strip())
    except ValueError:
        return None
    return val if val >= 0 else None


def _map_http_error(response: httpx.Response) -> ProviderError:
    status = response.status_code
    err_code = ""
    err_msg = response.text[:300]
    try:
        raw_json = response.json()
    except ValueError:
        raw_json = None

    if isinstance(raw_json, dict):
        err_obj = raw_json.get("error")
        if isinstance(err_obj, dict):
            err_code = str(err_obj.get("code") or "")
            if isinstance(err_obj.get("message"), str):
                err_msg = err_obj["message"]

    if status == 401:
        return ProviderError(PROVIDER_INVALID_CREDENTIALS, detail=err_msg)
    if status == 403:
        if "organization must be verified" in err_msg.lower():
            return ProviderError(
                PROVIDER_MODEL_UNAVAILABLE,
                detail=err_msg,
                detail_code=ORG_VERIFICATION_DETAIL_CODE,
            )
        return ProviderError(PROVIDER_BAD_RESPONSE, detail=err_msg)
    if status == 404:
        return ProviderError(PROVIDER_MODEL_UNAVAILABLE, detail=err_msg)
    if status == 429:
        if err_code == "insufficient_quota":
            return ProviderError(PROVIDER_QUOTA_EXCEEDED, detail=err_msg)
        return ProviderError(
            PROVIDER_RATE_LIMITED,
            retry_after=_parse_retry_after(response),
            detail=err_msg,
        )
    if status == 400 and err_code in _BLOCKED_CODES:
        return ProviderError(PROVIDER_CONTENT_BLOCKED, detail=err_msg)
    if status >= 500:
        return ProviderError(PROVIDER_UNAVAILABLE, detail=err_msg)
    return ProviderError(PROVIDER_BAD_RESPONSE, detail=err_msg)


def _parse_usage(payload: dict[str, Any]) -> Usage | None:
    usage = payload.get("usage")
    if not isinstance(usage, dict):
        return None
    inp = usage.get("input_tokens")
    out = usage.get("output_tokens")
    if isinstance(inp, int) and isinstance(out, int):
        return Usage(input_tokens=max(0, inp), output_tokens=max(0, out))
    return None


def _extract_caption_text(payload: dict[str, Any]) -> str:
    """Join the ``output_text`` blocks of the Responses API's ``message`` items.

    Raw REST responses have no top-level ``output_text`` (that is an SDK helper), and
    ``output`` also holds ``reasoning`` items, which are never part of the caption. A
    ``refusal`` block means the model declined, which is a content block, not bad output.
    """
    output = payload.get("output")
    if not isinstance(output, list):
        return ""
    chunks: list[str] = []
    for item in output:
        if not isinstance(item, dict) or item.get("type") != "message":
            continue
        content = item.get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "refusal":
                raise ProviderError(PROVIDER_CONTENT_BLOCKED, detail="model refusal") from None
            if block.get("type") == "output_text" and isinstance(block.get("text"), str):
                chunks.append(block["text"])
    return "".join(chunks).strip()


class OpenAIAdapter:
    """Stateless OpenAI REST API adapter over a shared ``httpx.AsyncClient``."""

    provider: Provider = Provider.OPENAI

    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http

    async def verify_credentials(self, key: SecretStr, *, timeout_s: float) -> None:
        """Authenticate the key against OpenAI's models listing."""
        await self._request("GET", "/models", key, timeout_s=timeout_s)

    async def generate_caption(
        self,
        key: SecretStr,
        req: CaptionRequest,
        *,
        timeout_s: float,
    ) -> CaptionResult:
        """Generate a post caption using OpenAI's Responses API."""
        payload = await self._request(
            "POST",
            "/responses",
            key,
            timeout_s=timeout_s,
            json_body={
                "model": req.model_id,
                "instructions": req.system_prompt,
                "input": req.user_prompt,
                "max_output_tokens": max(_MIN_OUTPUT_TOKENS, req.max_output_tokens()),
                # Don't keep user briefs on OpenAI's side: the Responses API stores
                # responses by default.
                "store": False,
            },
        )
        text = _extract_caption_text(payload)
        if not text:
            raise ProviderError(PROVIDER_BAD_RESPONSE, detail="empty output_text") from None
        return CaptionResult(text=text, usage=_parse_usage(payload))

    async def generate_image(
        self,
        key: SecretStr,
        req: ImageRequest,
        *,
        timeout_s: float,
    ) -> ImageResult:
        """Generate an image using OpenAI's Images Generations API."""
        payload = await self._request(
            "POST",
            "/images/generations",
            key,
            timeout_s=timeout_s,
            json_body={
                "model": req.model_id,
                "prompt": req.prompt,
                "size": (
                    f"{req.size[0]}x{req.size[1]}"
                    if req.size is not None
                    else _IMAGE_SIZE_MAP[req.aspect_ratio]
                ),
                # The adapter accepts PNG only, so ask for it rather than rely on a default.
                "output_format": "png",
            },
        )
        items = payload.get("data")
        if not isinstance(items, list) or not items or not isinstance(items[0], dict):
            raise ProviderError(PROVIDER_BAD_RESPONSE, detail="missing image data") from None
        raw_b64 = items[0].get("b64_json")
        if not isinstance(raw_b64, str):
            raise ProviderError(PROVIDER_BAD_RESPONSE, detail="missing b64_json") from None
        try:
            image_bytes = base64.b64decode(raw_b64, validate=True)
        except (binascii.Error, ValueError):
            raise ProviderError(PROVIDER_BAD_RESPONSE, detail="invalid b64_json") from None

        if not has_valid_image_signature(image_bytes, "image/png"):
            raise ProviderError(
                PROVIDER_BAD_RESPONSE,
                detail="image bytes failed PNG signature check",
            ) from None
        return ImageResult(data=image_bytes, mime_type="image/png", usage=_parse_usage(payload))

    async def _request(
        self,
        method: str,
        path: str,
        key: SecretStr,
        *,
        timeout_s: float,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        register_secret(key.get_secret_value())
        mapped_error: ProviderError | None = None
        response: httpx.Response | None = None
        try:
            response = await self._http.request(
                method,
                f"{_OPENAI_BASE_URL}{path}",
                headers={"Authorization": f"Bearer {key.get_secret_value()}"},
                json=json_body,
                timeout=timeout_s,
            )
        except httpx.TimeoutException as exc:
            mapped_error = ProviderError(PROVIDER_TIMEOUT, detail=str(exc))
        except httpx.TransportError as exc:
            mapped_error = ProviderError(PROVIDER_UNAVAILABLE, detail=str(exc))
        except httpx.HTTPError as exc:
            mapped_error = ProviderError(PROVIDER_BAD_RESPONSE, detail=str(exc))

        # Raise outside the except block so neither __cause__ nor __context__ retains
        # the httpx exception (which references the request containing the API key).
        if mapped_error is not None:
            raise mapped_error
        assert response is not None

        if response.status_code >= 400:
            raise _map_http_error(response)
        if not 200 <= response.status_code < 300:
            # Redirects are not followed, so a 3xx proves nothing about the key.
            raise ProviderError(
                PROVIDER_BAD_RESPONSE, detail=f"unexpected status {response.status_code}"
            )
        try:
            data = response.json()
        except ValueError:
            raise ProviderError(PROVIDER_BAD_RESPONSE, detail="invalid json") from None
        if not isinstance(data, dict):
            raise ProviderError(PROVIDER_BAD_RESPONSE, detail="non-object json") from None
        return data
