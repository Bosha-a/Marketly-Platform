"""Pure ASGI body-size guard for every route (009 research R3; security audit 2027-01-02).

FastAPI reads a JSON body before it checks the bearer token, so without a cap anyone could make
the server hold a huge body in memory. This middleware caps the body of every request:

- 6 MB on ``PUT /api/v1/brand-kits/{id}/logos/{kind}`` (``asset.too_large``);
- 512 KB everywhere else (``request.too_large``). The largest valid body is a 63,206 character
  Facebook caption, about 380 KB when every character is JSON-escaped.

A declared ``Content-Length`` over the cap is refused before any byte is read. Otherwise
(including ``Transfer-Encoding: chunked``) the received bytes are counted, and the request is cut
off as soon as they pass the cap.
"""

from __future__ import annotations

import re

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.errors import ASSET_TOO_LARGE, REQUEST_TOO_LARGE, build_error_response

MAX_LOGO_UPLOAD_BODY_BYTES = 6 * 1024 * 1024
MAX_BODY_BYTES = 512 * 1024
_LOGO_PUT_PATH_RE = re.compile(r"^/api/v1/brand-kits/[^/]+/logos/[^/]+$")


class _BodyTooLargeError(Exception):
    """Raised from ``receive`` once the streamed body passes the cap."""


class BodyLimitMiddleware:
    """Refuse request bodies over the route's cap with 413."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        is_logo = scope.get("method") == "PUT" and bool(
            _LOGO_PUT_PATH_RE.fullmatch(str(scope.get("path", "")))
        )
        limit = MAX_LOGO_UPLOAD_BODY_BYTES if is_logo else MAX_BODY_BYTES
        too_large = _too_large(is_logo=is_logo)

        content_length = _parse_content_length(scope)
        if content_length is not None and content_length > limit:
            await too_large(scope, receive, send)
            return

        received = 0
        exceeded = False
        response_started = False

        async def limited_receive() -> Message:
            nonlocal received, exceeded
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    exceeded = True
                    raise _BodyTooLargeError
            return message

        async def guarded_send(message: Message) -> None:
            nonlocal response_started
            if exceeded:
                # FastAPI turns a body-parsing failure into its own 400; send the 413 instead.
                if message["type"] == "http.response.start" and not response_started:
                    response_started = True
                    await too_large(scope, receive, send)
                return
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except _BodyTooLargeError:
            if response_started:
                raise
            await too_large(scope, receive, send)


def _too_large(*, is_logo: bool) -> ASGIApp:
    if is_logo:
        return build_error_response(
            status=413,
            code=ASSET_TOO_LARGE,
            message="Logo file is too large. Maximum size is 5 MB.",
        )
    return build_error_response(
        status=413, code=REQUEST_TOO_LARGE, message="Request body is too large."
    )


def _parse_content_length(scope: Scope) -> int | None:
    for name, value in scope.get("headers", ()):
        if name.lower() == b"content-length":
            try:
                return int(value.decode("ascii").strip())
            except (UnicodeDecodeError, ValueError):
                return None
    return None
