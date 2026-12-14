"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import APIRouter, Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from starlette.datastructures import Headers
from starlette.responses import Response

from app.auth.deps import get_current_user
from app.auth.jwt import JwksCache
from app.config import Settings, get_settings
from app.errors import REQUEST_MALFORMED, build_error_response, install_error_handlers
from app.generation.runner import JobRunner
from app.logging import install_redaction
from app.middleware.request_id import RequestIdMiddleware, UnhandledErrorMiddleware
from app.middleware.upload_limit import LogoUploadLimitMiddleware
from app.providers import close_http_client, get_adapter, get_registry, open_http_client
from app.routers.brand_kits import router as brand_kits_router
from app.routers.content import router as content_router
from app.routers.credentials import router as credentials_router
from app.routers.generations import router as generations_router
from app.routers.health import router as health_router
from app.routers.me import router as me_router
from app.routers.models import router as models_router
from app.schemas.common import ErrorEnvelope
from app.services.credentials import close_pool


class EnvelopeCORSMiddleware(CORSMiddleware):
    """CORSMiddleware whose rejected preflights use the shared ErrorEnvelope."""

    def preflight_response(self, request_headers: Headers) -> Response:
        response = super().preflight_response(request_headers)
        if response.status_code < 400:
            return response
        cors_headers = {
            k: v
            for k, v in response.headers.items()
            if k.lower() not in {"content-length", "content-type"}
        }
        return build_error_response(
            status=response.status_code,
            code=REQUEST_MALFORMED,
            message="CORS preflight request was rejected.",
            headers=cors_headers,
        )


def _install_custom_openapi(app: FastAPI) -> None:
    """Replace FastAPI default 422 validation schemas with ErrorEnvelope."""

    def custom_openapi() -> dict[str, Any]:
        if app.openapi_schema is not None:
            return app.openapi_schema

        schema = get_openapi(
            title=app.title,
            version=app.version,
            routes=app.routes,
        )
        components = schema.setdefault("components", {})
        schemas = components.setdefault("schemas", {})

        if "ErrorEnvelope" not in schemas:
            envelope_schema = ErrorEnvelope.model_json_schema(
                ref_template="#/components/schemas/{model}"
            )
            defs = envelope_schema.pop("$defs", {})
            for name, definition in defs.items():
                schemas.setdefault(name, definition)
            schemas["ErrorEnvelope"] = envelope_schema

        internal_error_response = {
            "description": "Internal server error",
            "content": {
                "application/json": {"schema": {"$ref": "#/components/schemas/ErrorEnvelope"}}
            },
        }
        for path_item in schema.get("paths", {}).values():
            if not isinstance(path_item, dict):
                continue
            for operation in path_item.values():
                if not isinstance(operation, dict):
                    continue
                responses = operation.setdefault("responses", {})
                responses.setdefault("500", internal_error_response)
                if "422" in responses:
                    responses["422"] = {
                        "description": "Validation failed",
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/ErrorEnvelope"}
                            }
                        },
                    }

        schemas.pop("HTTPValidationError", None)
        schemas.pop("ValidationError", None)
        app.openapi_schema = schema
        return schema

    app.openapi = custom_openapi  # type: ignore[method-assign]


def create_app(
    settings: Settings | None = None,
    *,
    http_client: httpx.AsyncClient | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application."""
    install_redaction()
    resolved = settings if settings is not None else get_settings()
    get_registry(resolved)
    is_prod = resolved.environment == "production"
    jwks_url = f"{str(resolved.supabase_url).rstrip('/')}/auth/v1/.well-known/jwks.json"

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI) -> AsyncIterator[None]:
        owns_client = http_client is None
        client = http_client if http_client is not None else httpx.AsyncClient(timeout=5.0)
        app_instance.state.jwks = JwksCache(client, jwks_url)
        job_runner = JobRunner()
        app_instance.state.job_runner = job_runner
        if getattr(app_instance.state, "adapter_factory", None) is None:
            app_instance.state.adapter_factory = get_adapter
        await open_http_client()
        try:
            yield
        finally:
            await job_runner.shutdown(10.0)
            await close_http_client()
            await close_pool()
            if owns_client:
                await client.aclose()

    app = FastAPI(
        title="Marketly El Posts API",
        version="0.1.0",
        docs_url=None if is_prod else "/api/v1/docs",
        redoc_url=None,
        openapi_url=None if is_prod else "/api/v1/openapi.json",
        swagger_ui_oauth2_redirect_url=None,
        lifespan=lifespan,
    )
    app.state.settings = resolved
    app.state.adapter_factory = get_adapter
    install_error_handlers(app)

    # Starlette runs the last-added middleware outermost. Resulting order, outermost first:
    # RequestIdMiddleware -> CORSMiddleware -> UnhandledErrorMiddleware ->
    # LogoUploadLimitMiddleware -> routes.
    app.add_middleware(LogoUploadLimitMiddleware)
    app.add_middleware(UnhandledErrorMiddleware)
    app.add_middleware(
        EnvelopeCORSMiddleware,
        allow_origins=resolved.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Idempotency-Key",
            "X-Request-ID",
        ],
        expose_headers=["X-Request-ID", "Retry-After", "Idempotent-Replayed"],
        max_age=600,
    )
    # Added after CORSMiddleware so RequestIdMiddleware runs outermost (including preflight).
    app.add_middleware(RequestIdMiddleware)

    app.include_router(health_router)

    protected = APIRouter(dependencies=[Depends(get_current_user)])
    protected.include_router(me_router)
    protected.include_router(credentials_router)
    protected.include_router(models_router)
    protected.include_router(brand_kits_router)
    protected.include_router(generations_router)
    protected.include_router(content_router)
    app.include_router(protected)

    _install_custom_openapi(app)
    return app
