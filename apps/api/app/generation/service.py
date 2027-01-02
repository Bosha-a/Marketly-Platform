"""Post generation orchestration service and FastAPI dependency (010)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import Depends, Request
from postgrest.exceptions import APIError as PostgrestAPIError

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
    STORAGE_LIMIT_REACHED,
    STORAGE_LIMIT_REACHED_MESSAGE,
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
from app.schemas.content import RegenerateRequest
from app.schemas.credentials import Provider
from app.schemas.generations import GenerationCreate, GenerationOut
from app.services.brand_kits import BrandKitService, get_brand_kit_service
from app.services.credentials import StoredKey
from app.services.credentials.service import CredentialsService

MIN_TOKEN_LIFETIME_S = 360.0
SOURCE_CONTENT_FKEY = "generations_source_content_user_fkey"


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
        replay = await self._check_replay(idem_key, request_hash)
        if replay is not None:
            return replay

        self._require_token_lifetime()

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
        await self._require_image_storage(req.output)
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

        return await self._admit(
            row_payload,
            idem_key,
            request_hash,
            selection.provider,
            stored_key,
        )

    async def regenerate(
        self,
        content_id: UUID,
        req: RegenerateRequest,
        idem_key: str | None = None,
    ) -> tuple[GenerationOut, bool]:
        """Validate preconditions in R1 order, admit via ``start_generation``, and submit."""
        source = await self._repo.source_for(content_id)
        if source is None:
            raise not_found("content")
        source_gen = source.get("generations")
        if not isinstance(source_gen, dict):
            raise not_found("content")

        request_hash = request_hash_for(f"content.regenerate.v1:{content_id}", req)
        replay = await self._check_replay(idem_key, request_hash)
        if replay is not None:
            return replay

        self._require_token_lifetime()

        output_mode: Literal["caption", "caption_and_image"] = (
            "caption" if req.scope == "caption" else "caption_and_image"
        )
        selection = self._registry.require_selection(
            req.provider,
            req.text_model,
            req.image_model,
            output_mode,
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
        await self._require_image_storage(output_mode)
        stored_key = await self._credentials.get_key_for_job(self._user.id, selection.provider)

        row_payload: dict[str, Any] = {
            "id": str(uuid4()),
            "brand_kit_id": str(req.brand_kit_id),
            "brand_kit_snapshot": kit_snapshot,
            "platform": source_gen["platform"],
            "provider": selection.provider.value,
            "text_model": selection.text_model,
            "image_model": selection.image_model,
            "brief": source_gen["brief"],
            "goal": source_gen["goal"],
            "call_to_action": source_gen.get("call_to_action"),
            "include_hashtags": bool(source_gen["include_hashtags"]),
            "output": output_mode,
            "logo_overlay": (
                req.logo_overlay.model_dump(mode="json") if req.logo_overlay else None
            ),
            "prompt_version": PROMPT_VERSION,
            "source_content_id": str(content_id),
            "regenerate_scope": req.scope,
        }

        try:
            return await self._admit(
                row_payload,
                idem_key,
                request_hash,
                selection.provider,
                stored_key,
            )
        except PostgrestAPIError as exc:
            # The post was deleted after it was read above.
            if exc.code == "23503" and SOURCE_CONTENT_FKEY in (exc.message or ""):
                raise not_found("content") from exc
            raise

    async def _check_replay(
        self,
        idem_key: str | None,
        request_hash: str,
    ) -> tuple[GenerationOut, bool] | None:
        if idem_key is None:
            return None
        existing = await self._repo.find_by_key(idem_key)
        if existing is None:
            return None
        if existing.get("request_hash") != request_hash:
            raise ApiError(
                status=409,
                code=IDEMPOTENCY_KEY_REUSED,
                message=IDEMPOTENCY_KEY_REUSED_MESSAGE,
            )
        # An admitted but undispatched row falls through: the checks below must pass
        # before this request may run it (see ``_replay``).
        if not self._needs_dispatch(existing):
            return _to_out(existing), True
        return None

    async def _require_image_storage(self, output: str) -> None:
        """Refuse before the provider is paid for an image that couldn't be saved."""
        if output == "caption_and_image" and await self._repo.image_storage_full():
            raise ApiError(
                status=409,
                code=STORAGE_LIMIT_REACHED,
                message=STORAGE_LIMIT_REACHED_MESSAGE,
            )

    def _require_token_lifetime(self) -> None:
        remaining_s = (self._user.expires_at - datetime.now(UTC)).total_seconds()
        if remaining_s < MIN_TOKEN_LIFETIME_S:
            raise ApiError(
                status=401,
                code=AUTH_TOKEN_EXPIRED,
                message=AUTH_MESSAGES[AUTH_TOKEN_EXPIRED],
                headers={"WWW-Authenticate": "Bearer"},
            )

    async def _admit(
        self,
        row_payload: dict[str, Any],
        idem_key: str | None,
        request_hash: str,
        provider: Provider,
        stored_key: StoredKey,
    ) -> tuple[GenerationOut, bool]:
        """Reserve a slot, call ``start_generation``, map errors, and submit or replay."""
        new_id = UUID(str(row_payload["id"]))
        # The in-process slot bounds running jobs in a way owner writes to ``status`` can't
        # lift. start_generation refuses to insert without one, so a refusal leaves the key
        # free; replays never need one. The claim marks the new id as this process's to run.
        reserved = self._job_runner.reserve(self._user.id)
        self._job_runner.try_claim(new_id)
        try:
            result = await self._repo.start(
                row_payload,
                idem_key,
                request_hash,
                slot_available=reserved,
            )
            if result.outcome == "created" and result.row is not None:
                return self._submit(result.row, stored_key, provider), False
            self._job_runner.unclaim(new_id)
            if result.outcome == "replayed" and result.row is not None:
                return self._replay(result.row, stored_key, provider, reserved), True
        except BaseException:
            self._job_runner.unclaim(new_id)
            if reserved:
                self._job_runner.release(self._user.id)
            raise
        if reserved:
            self._job_runner.release(self._user.id)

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

        raise ApiError(status=500, code=INTERNAL_ERROR, message=INTERNAL_ERROR_MESSAGE)

    def _needs_dispatch(self, row: dict[str, Any]) -> bool:
        """True for a queued row that no task or admission in this process owns.

        Such a row was admitted but never handed to a task: its response was lost before the
        submit, the process restarted before the job started, or ``start_generation`` was
        called directly. It made no provider call yet, so running it once is safe.
        """
        return row.get("status") == "queued" and not self._job_runner.is_claimed(
            UUID(str(row["id"]))
        )

    def _submit(
        self, row: dict[str, Any], stored_key: StoredKey, provider: Provider
    ) -> GenerationOut:
        """Hand ``row`` to a task, which takes over the caller's slot and claim."""
        out = _to_out(row)
        adapter = self._adapter_factory(provider, settings=self._settings)
        self._job_runner.submit(
            UUID(str(row["id"])),
            self._execute_job(row, stored_key, adapter),
            user_id=self._user.id,
        )
        return out

    def _replay(
        self,
        row: dict[str, Any],
        stored_key: StoredKey,
        provider: Provider,
        reserved: bool,
    ) -> GenerationOut:
        """Return a replayed row, running it first if it was admitted but never dispatched."""
        gen_id = UUID(str(row["id"]))
        if reserved and row.get("status") == "queued" and self._job_runner.try_claim(gen_id):
            try:
                return self._submit(row, stored_key, provider)
            except BaseException:
                self._job_runner.unclaim(gen_id)
                raise
        if reserved:
            self._job_runner.release(self._user.id)
        return _to_out(row)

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
