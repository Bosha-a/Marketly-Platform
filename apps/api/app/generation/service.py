"""Post generation orchestration service and FastAPI dependency (010)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import Depends, Request

from app.auth.deps import CurrentUser, get_current_user
from app.config import Settings
from app.db.user_db import UserDb, get_user_db, user_db_for
from app.errors import (
    AUTH_MESSAGES,
    AUTH_TOKEN_EXPIRED,
    BRAND_KIT_LOGO_MISSING,
    BRAND_KIT_LOGO_MISSING_MESSAGE,
    GENERATION_NOT_CANCELABLE,
    GENERATION_NOT_CANCELABLE_MESSAGE,
    IDEMPOTENCY_KEY_REUSED,
    IDEMPOTENCY_KEY_REUSED_MESSAGE,
    INTERNAL_ERROR,
    INTERNAL_ERROR_MESSAGE,
    RATE_LIMITED_CONCURRENT,
    RATE_LIMITED_CONCURRENT_MESSAGE,
    RATE_LIMITED_PER_MINUTE,
    VALIDATION_FAILED,
    ApiError,
    not_found,
    rate_limited_per_minute_message,
)
from app.generation.idempotency import GENERATION_CREATE_SCOPE, request_hash_for
from app.generation.runner import (
    JobRunner,
    UserGeneratedStorage,
    UserLogoSource,
    run_generation,
)
from app.middleware.request_id import request_id_var
from app.prompts import PROMPT_VERSION
from app.providers import ModelRegistry, ProviderAdapter, get_registry
from app.repositories.generations import GenerationRepo
from app.schemas.common import ErrorBody
from app.schemas.credentials import Provider
from app.schemas.generations import GenerationCreate, GenerationOut
from app.services.brand_kits import BrandKitService, get_brand_kit_service
from app.services.credentials import StoredKey
from app.services.credentials.service import CredentialsService

MIN_TOKEN_LIFETIME_S = 360.0


def _active_request_id() -> UUID:
    raw = request_id_var.get()
    if raw:
        try:
            return UUID(raw)
        except ValueError:
            pass
    return uuid4()


def _to_out(row: dict[str, Any]) -> GenerationOut:
    raw_error = row.get("error")
    error_body: ErrorBody | None = None
    if isinstance(raw_error, dict):
        error_body = ErrorBody(
            code=str(raw_error["code"]),
            message=str(raw_error["message"]),
            details=dict(raw_error.get("details") or {}),
            request_id=_active_request_id(),
        )
    return GenerationOut.model_validate(
        {
            "id": row["id"],
            "status": row["status"],
            "stage": row.get("stage"),
            "platform": row["platform"],
            "provider": row["provider"],
            "text_model": row["text_model"],
            "image_model": row.get("image_model"),
            "error": error_body,
            "content_id": row.get("content_id"),
            "created_at": row["created_at"],
            "started_at": row.get("started_at"),
            "finished_at": row.get("finished_at"),
        }
    )


def _concurrent_limit_error(retry_after_s: int) -> ApiError:
    return ApiError(
        status=429,
        code=RATE_LIMITED_CONCURRENT,
        message=RATE_LIMITED_CONCURRENT_MESSAGE,
        details={"retry_after_s": retry_after_s},
        headers={"Retry-After": str(retry_after_s)},
    )


class GenerationService:
    """User-scoped orchestration for starting and polling post generation jobs."""

    def __init__(
        self,
        *,
        repo: GenerationRepo,
        user: CurrentUser,
        settings: Settings,
        registry: ModelRegistry,
        brand_kits: BrandKitService,
        credentials: CredentialsService,
        job_runner: JobRunner,
        adapter_factory: Callable[..., ProviderAdapter],
    ) -> None:
        self._repo = repo
        self._user = user
        self._settings = settings
        self._registry = registry
        self._brand_kits = brand_kits
        self._credentials = credentials
        self._job_runner = job_runner
        self._adapter_factory = adapter_factory

    async def start(
        self,
        req: GenerationCreate,
        idem_key: str | None = None,
    ) -> tuple[GenerationOut, bool]:
        """Validate preconditions, admit via ``start_generation``, and submit the job."""
        if req.logo_overlay is not None and req.output != "caption_and_image":
            raise ApiError(
                status=422,
                code=VALIDATION_FAILED,
                message="A logo overlay needs an image. Choose caption and image, or turn it off.",
                details={"fields": {"logo_overlay": "requires_image"}},
            )

        request_hash = request_hash_for(GENERATION_CREATE_SCOPE, req)
        if idem_key is not None:
            existing = await self._repo.find_by_key(idem_key)
            if existing is not None:
                if existing.get("request_hash") == request_hash:
                    return _to_out(existing), True
                raise ApiError(
                    status=409,
                    code=IDEMPOTENCY_KEY_REUSED,
                    message=IDEMPOTENCY_KEY_REUSED_MESSAGE,
                )

        remaining_s = (self._user.expires_at - datetime.now(UTC)).total_seconds()
        if remaining_s < MIN_TOKEN_LIFETIME_S:
            raise ApiError(
                status=401,
                code=AUTH_TOKEN_EXPIRED,
                message=AUTH_MESSAGES[AUTH_TOKEN_EXPIRED],
                headers={"WWW-Authenticate": "Bearer"},
            )

        selection = self._registry.require_selection(
            req.provider,
            req.text_model,
            req.image_model,
            req.output,
        )

        kit_snapshot = await self._brand_kits.snapshot_for_kit(req.brand_kit_id)
        if req.logo_overlay is not None:
            kind = req.logo_overlay.logo.value
            if not any(logo.get("kind") == kind for logo in kit_snapshot.get("logos", [])):
                raise ApiError(
                    status=422,
                    code=BRAND_KIT_LOGO_MISSING,
                    message=BRAND_KIT_LOGO_MISSING_MESSAGE,
                    details={"logo": kind},
                )
        stored_key = await self._credentials.get_key_for_job(self._user.id, selection.provider)

        row_payload: dict[str, Any] = {
            "id": str(uuid4()),
            "brand_kit_id": str(req.brand_kit_id),
            "brand_kit_snapshot": kit_snapshot,
            "platform": req.platform.value,
            "provider": selection.provider.value,
            "text_model": selection.text_model,
            "image_model": selection.image_model,
            "brief": req.brief,
            "goal": req.goal,
            "call_to_action": req.call_to_action,
            "include_hashtags": req.include_hashtags,
            "output": req.output,
            "logo_overlay": (
                req.logo_overlay.model_dump(mode="json") if req.logo_overlay else None
            ),
            "prompt_version": PROMPT_VERSION,
        }

        result = await self._repo.start(
            row_payload,
            idem_key,
            request_hash,
        )

        if result.outcome == "replayed" and result.row is not None:
            return _to_out(result.row), True

        if result.outcome == "key_reused":
            raise ApiError(
                status=409,
                code=IDEMPOTENCY_KEY_REUSED,
                message=IDEMPOTENCY_KEY_REUSED_MESSAGE,
            )

        if result.outcome == "rate_limited.per_minute":
            delay = result.retry_after_s if result.retry_after_s is not None else 60
            raise ApiError(
                status=429,
                code=RATE_LIMITED_PER_MINUTE,
                message=rate_limited_per_minute_message(delay),
                details={"retry_after_s": delay},
                headers={"Retry-After": str(delay)},
            )

        if result.outcome == "rate_limited.concurrent":
            raise _concurrent_limit_error(
                result.retry_after_s if result.retry_after_s is not None else 10
            )

        if result.outcome != "created" or result.row is None:
            raise ApiError(status=500, code=INTERNAL_ERROR, message=INTERNAL_ERROR_MESSAGE)

        row = result.row
        gen_id = UUID(str(row["id"]))
        # start_generation counts rows whose status the owner can write, so the database can
        # admit a 4th job while 3 provider calls still run. The in-process slot is the bound
        # that client writes can't lift: without one, the new row is canceled and refused.
        if not self._job_runner.reserve(self._user.id):
            await self._repo.cancel(gen_id)
            raise _concurrent_limit_error(10)
        try:
            adapter = self._adapter_factory(selection.provider, settings=self._settings)
            out = _to_out(row)
        except BaseException:
            self._job_runner.release(self._user.id)
            raise
        # From here the task owns the slot and frees it when it ends.
        self._job_runner.submit(
            gen_id,
            self._execute_job(row, stored_key, adapter),
            user_id=self._user.id,
        )
        return out, False

    async def _execute_job(
        self,
        row: dict[str, Any],
        stored_key: StoredKey,
        adapter: ProviderAdapter,
    ) -> None:
        job_db = user_db_for(self._user.id, self._user.access_token, self._settings)
        try:
            await run_generation(
                row,
                api_key=stored_key.key,
                key_revision=stored_key.revision,
                adapter=adapter,
                repo=GenerationRepo(job_db, self._user.id),
                storage=UserGeneratedStorage(job_db),
                credentials=self._credentials,
                image_model_entry=(
                    self._registry.get(str(row["image_model"])) if row["image_model"] else None
                ),
                logo_source=UserLogoSource(job_db, self._user.id),
            )
        finally:
            await job_db.aclose()

    async def get(self, generation_id: UUID) -> GenerationOut:
        """Fetch generation status by ID or raise 404 ``generation.not_found``."""
        row = await self._repo.get(generation_id)
        if row is None:
            raise not_found("generation")
        return _to_out(row)

    async def cancel(self, generation_id: UUID) -> GenerationOut:
        """Cancel a queued or running generation, or raise 404/409."""
        row = await self._repo.cancel(generation_id)
        if row is None:
            existing = await self._repo.get(generation_id)
            if existing is None:
                raise not_found("generation")
            raise ApiError(
                status=409,
                code=GENERATION_NOT_CANCELABLE,
                message=GENERATION_NOT_CANCELABLE_MESSAGE,
            )
        self._job_runner.cancel(generation_id)
        return _to_out(row)


def _default_adapter_factory(provider: Provider, *, settings: Settings | None = None) -> Any:
    from app.providers import get_adapter

    return get_adapter(provider, settings=settings)


def get_generation_service(
    request: Request,
    user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[UserDb, Depends(get_user_db)],
    brand_kits: Annotated[BrandKitService, Depends(get_brand_kit_service)],
) -> GenerationService:
    """Resolve ``GenerationService`` scoped to the authenticated caller."""
    settings: Settings = request.app.state.settings
    registry = get_registry(settings)
    job_runner: JobRunner = request.app.state.job_runner
    adapter_factory = getattr(request.app.state, "adapter_factory", _default_adapter_factory)
    return GenerationService(
        repo=GenerationRepo(db, user.id),
        user=user,
        settings=settings,
        registry=registry,
        brand_kits=brand_kits,
        credentials=CredentialsService(settings),
        job_runner=job_runner,
        adapter_factory=adapter_factory,
    )
