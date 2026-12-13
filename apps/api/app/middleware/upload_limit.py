"""Pure ASGI body-size guard for logo upload routes (T024, research R3).

Starlette parses (and spools to disk) the whole multipart body before the route runs, so the
5 MB check in the service comes too late to protect the server. This middleware caps the body
at 6 MB on ``PUT /api/v1/brand-kits/{id}/logos/{kind}``:

- a declared ``Content-Length`` over the cap is refused before any byte is read;
- otherwise (including ``Transfer-Encoding: chunked``) the received bytes are counted, and the
  request is cut off as soon as they pass the cap.
"""

from __future__ import annotations

import re

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.errors import ASSET_TOO_LARGE, build_error_response

MAX_LOGO_UPLOAD_BODY_BYTES = 6 * 1024 * 1024
_LOGO_PUT_PATH_RE = re.compile(r"^/api/v1/brand-kits/[^/]+/logos/[^/]+$")
_TOO_LARGE_MESSAGE = "Logo file is too large. Maximum size is 5 MB."


class _BodyTooLargeError(Exception):
    """Raised from ``receive`` once the streamed body passes the cap."""


class LogoUploadLimitMiddleware:
    """Refuse logo upload bodies over 6 MB with 413 ``asset.too_large``."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not (
            scope["type"] == "http"
            and scope.get("method") == "PUT"
            and _LOGO_PUT_PATH_RE.fullmatch(str(scope.get("path", "")))
        ):
            await self.app(scope, receive, send)
            return

        content_length = _parse_content_length(scope)
        if content_length is not None and content_length > MAX_LOGO_UPLOAD_BODY_BYTES:
            await _too_large()(scope, receive, send)
            return

        received = 0
        exceeded = False
        response_started = False

        async def limited_receive() -> Message:
            nonlocal received, exceeded
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > MAX_LOGO_UPLOAD_BODY_BYTES:
                    exceeded = True
                    raise _BodyTooLargeError
            return message

        async def guarded_send(message: Message) -> None:
            nonlocal response_started
            if exceeded:
                # FastAPI turns a body-parsing failure into its own 400; send the 413 instead.
                if message["type"] == "http.response.start" and not response_started:
                    response_started = True
                    await _too_large()(scope, receive, send)
                return
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except _BodyTooLargeError:
            if response_started:
                raise
            await _too_large()(scope, receive, send)


def _too_large() -> ASGIApp:
    return build_error_response(status=413, code=ASSET_TOO_LARGE, message=_TOO_LARGE_MESSAGE)


def _parse_content_length(scope: Scope) -> int | None:
    for name, value in scope.get("headers", ()):
        if name.lower() == b"content-length":
            try:
                return int(value.decode("ascii").strip())
            except (UnicodeDecodeError, ValueError):
                return None
    return None
