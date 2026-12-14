"""Google Gemini HTTP adapter implementing ``ProviderAdapter``."""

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
    ImageMimeType,
    ImageRequest,
    ImageResult,
    Usage,
    has_valid_image_signature,
)
from app.providers.errors import ProviderError
from app.schemas.credentials import Provider

_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"

_ASPECT_RATIO_MAP: dict[AspectRatio, str] = {
    "1:1": "1:1",
    "4:5": "4:5",
    "1.91:1": "16:9",
}

_ALLOWED_IMAGE_MIMES: frozenset[str] = frozenset({"image/png", "image/jpeg", "image/webp"})
_BLOCKED_FINISH_REASONS: frozenset[str] = frozenset(
    {
        "SAFETY",
        "RECITATION",
        "PROHIBITED_CONTENT",
        "BLOCKLIST",
        "SPII",
        # Image models report refusals with their own reasons.
        "IMAGE_SAFETY",
        "IMAGE_PROHIBITED_CONTENT",
        "IMAGE_RECITATION",
    }
)


def _parse_retry_delay_seconds(raw: object) -> float | None:
    if not isinstance(raw, str):
        return None
    text = raw.strip().lower()
    if text.endswith("s"):
        text = text[:-1]
    try:
        value = float(text)
    except ValueError:
        return None
    return value if value >= 0 else None


def _parse_gemini_retry_after(details: list[Any], response: httpx.Response) -> float | None:
    for item in details:
        if isinstance(item, dict) and "retryDelay" in item:
            parsed = _parse_retry_delay_seconds(item.get("retryDelay"))
            if parsed is not None:
                return parsed
    header = response.headers.get("Retry-After")
    if header is not None:
        return _parse_retry_delay_seconds(header)
    return None


def _is_quota_exhausted(details: list[Any]) -> bool:
    """Tell a spent quota apart from a short-term rate limit on a Gemini 429.

    Gemini attaches ``QuotaFailure`` to every 429, per-minute limits included, so its
    presence alone means nothing. Only a violation whose quota is per day or per month is
    a spent quota the user must fix. Anything else, including a bare ``QuotaFailure``,
    is treated as a temporary rate limit and retried.
    """
    for item in details:
        if not isinstance(item, dict):
            continue
        if "QuotaFailure" not in str(item.get("@type", "")):
            continue
        violations = item.get("violations")
        if not isinstance(violations, list):
            continue
        for violation in violations:
            if not isinstance(violation, dict):
                continue
            ids = " ".join(
                str(violation.get(field) or "") for field in ("quotaId", "quotaMetric")
            ).lower()
            if "perday" in ids or "permonth" in ids:
                return True
    return False


def _map_http_error(response: httpx.Response) -> ProviderError:
    status = response.status_code
    err_status = ""
    err_msg = response.text[:300]
    details: list[Any] = []
    try:
        raw_json = response.json()
    except ValueError:
        raw_json = None

    if isinstance(raw_json, dict):
        err_obj = raw_json.get("error")
        if isinstance(err_obj, dict):
            err_status = str(err_obj.get("status") or "")
            if isinstance(err_obj.get("message"), str):
                err_msg = err_obj["message"]
            raw_details = err_obj.get("details")
            if isinstance(raw_details, list):
                details = raw_details

    is_invalid_key_400 = status == 400 and (
        err_status == "API_KEY_INVALID"
        or any(
            isinstance(item, dict) and item.get("reason") == "API_KEY_INVALID" for item in details
        )
    )
    if status in {401, 403} or is_invalid_key_400:
        return ProviderError(PROVIDER_INVALID_CREDENTIALS, detail=err_msg)
    if status == 404:
        return ProviderError(PROVIDER_MODEL_UNAVAILABLE, detail=err_msg)
    if status == 429:
        if _is_quota_exhausted(details):
            return ProviderError(PROVIDER_QUOTA_EXCEEDED, detail=err_msg)
        return ProviderError(
            PROVIDER_RATE_LIMITED,
            retry_after=_parse_gemini_retry_after(details, response),
            detail=err_msg,
        )
    if status >= 500:
        return ProviderError(PROVIDER_UNAVAILABLE, detail=err_msg)
    return ProviderError(PROVIDER_BAD_RESPONSE, detail=err_msg)


def _check_safety_blocks(payload: dict[str, Any]) -> None:
    feedback = payload.get("promptFeedback")
    if isinstance(feedback, dict) and feedback.get("blockReason"):
        raise ProviderError(
            PROVIDER_CONTENT_BLOCKED,
            detail=f"promptFeedback.blockReason={feedback.get('blockReason')}",
        ) from None
    candidates = payload.get("candidates")
    if isinstance(candidates, list) and candidates and isinstance(candidates[0], dict):
        finish_reason = str(candidates[0].get("finishReason") or "")
        if finish_reason in _BLOCKED_FINISH_REASONS:
            raise ProviderError(
                PROVIDER_CONTENT_BLOCKED,
                detail=f"finishReason={finish_reason}",
            ) from None


def _parse_usage(payload: dict[str, Any]) -> Usage | None:
    meta = payload.get("usageMetadata")
    if not isinstance(meta, dict):
        return None
    prompt_tokens = meta.get("promptTokenCount")
    output_tokens = meta.get("candidatesTokenCount")
    if isinstance(prompt_tokens, int) and isinstance(output_tokens, int):
        return Usage(input_tokens=max(0, prompt_tokens), output_tokens=max(0, output_tokens))
    return None


def _first_candidate_parts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    _check_safety_blocks(payload)
    candidates = payload.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        raise ProviderError(PROVIDER_BAD_RESPONSE, detail="missing candidates") from None
    first = candidates[0]
    if not isinstance(first, dict):
        return []
    content = first.get("content")
    if not isinstance(content, dict):
        return []
    parts = content.get("parts")
    if not isinstance(parts, list):
        return []
    return [part for part in parts if isinstance(part, dict)]


class GeminiAdapter:
    """Stateless Gemini REST API adapter over a shared ``httpx.AsyncClient``."""

    provider: Provider = Provider.GEMINI

    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http

    async def verify_credentials(self, key: SecretStr, *, timeout_s: float) -> None:
        """Authenticate the key with a lightweight model list call."""
        await self._request(
            "GET",
            "/models",
            key,
            timeout_s=timeout_s,
            params={"pageSize": "1"},
        )

    async def generate_caption(
        self,
        key: SecretStr,
        req: CaptionRequest,
        *,
        timeout_s: float,
    ) -> CaptionResult:
        """Generate a post caption using Gemini ``generateContent``."""
        payload = await self._request(
            "POST",
            f"/models/{req.model_id}:generateContent",
            key,
            timeout_s=timeout_s,
            json_body={
                "systemInstruction": {"parts": [{"text": req.system_prompt}]},
                "contents": [{"parts": [{"text": req.user_prompt}]}],
                "generationConfig": {"maxOutputTokens": req.max_output_tokens()},
            },
        )
        parts = _first_candidate_parts(payload)
        # Skip thinking parts: they are the model's reasoning, not the caption.
        texts = [
            part["text"]
            for part in parts
            if isinstance(part.get("text"), str) and not part.get("thought")
        ]
        joined = "".join(texts).strip()
        if not joined:
            raise ProviderError(PROVIDER_BAD_RESPONSE, detail="empty caption text") from None

        return CaptionResult(text=joined, usage=_parse_usage(payload))

    async def generate_image(
        self,
        key: SecretStr,
        req: ImageRequest,
        *,
        timeout_s: float,
    ) -> ImageResult:
        """Generate an image using Gemini ``generateContent`` with image config."""
        if req.size is not None:
            # The catalog never gives a Gemini model a size_step, so this is a programming error.
            raise ValueError("Gemini image models take an aspect ratio, not a size")
        payload = await self._request(
            "POST",
            f"/models/{req.model_id}:generateContent",
            key,
            timeout_s=timeout_s,
            json_body={
                "contents": [{"parts": [{"text": req.prompt}]}],
                "generationConfig": {
                    "responseModalities": ["IMAGE"],
                    "imageConfig": {"aspectRatio": _ASPECT_RATIO_MAP[req.aspect_ratio]},
                },
            },
        )
        for part in _first_candidate_parts(payload):
            inline = part.get("inlineData")
            if not isinstance(inline, dict):
                continue
            raw_b64 = inline.get("data")
            raw_mime = str(inline.get("mimeType") or "image/png")
            mime_type: ImageMimeType
            if raw_mime == "image/png":
                mime_type = "image/png"
            elif raw_mime == "image/jpeg":
                mime_type = "image/jpeg"
            elif raw_mime == "image/webp":
                mime_type = "image/webp"
            else:
                raise ProviderError(PROVIDER_BAD_RESPONSE, detail="unsupported mime_type") from None
            if not isinstance(raw_b64, str):
                raise ProviderError(PROVIDER_BAD_RESPONSE, detail="invalid inlineData") from None
            try:
                image_bytes = base64.b64decode(raw_b64, validate=True)
            except (binascii.Error, ValueError):
                raise ProviderError(PROVIDER_BAD_RESPONSE, detail="invalid image base64") from None
            if not has_valid_image_signature(image_bytes, mime_type):
                raise ProviderError(
                    PROVIDER_BAD_RESPONSE,
                    detail="image bytes failed signature check",
                ) from None
            return ImageResult(data=image_bytes, mime_type=mime_type, usage=_parse_usage(payload))

        raise ProviderError(PROVIDER_BAD_RESPONSE, detail="missing inline image data") from None

    async def _request(
        self,
        method: str,
        path: str,
        key: SecretStr,
        *,
        timeout_s: float,
        params: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        register_secret(key.get_secret_value())
        mapped_error: ProviderError | None = None
        response: httpx.Response | None = None
        try:
            response = await self._http.request(
                method,
                f"{_GEMINI_BASE_URL}{path}",
                headers={"x-goog-api-key": key.get_secret_value()},
                params=params,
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
