"""In-process asyncio job runner and background post generation pipeline (R1, R3, R4)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Coroutine
from datetime import UTC, datetime
from functools import partial
from typing import Any, Protocol
from uuid import UUID, uuid4

import anyio.to_thread
from postgrest.exceptions import APIError as PostgrestAPIError
from pydantic import SecretStr
from storage3.exceptions import StorageApiError

from app.db.user_db import UserDb
from app.domain.platforms import PLATFORMS
from app.errors import (
    BRAND_KIT_LOGO_MISSING,
    BRAND_KIT_LOGO_MISSING_MESSAGE,
    CONTENT_SOURCE_DELETED,
    CONTENT_SOURCE_DELETED_MESSAGE,
    INTERNAL_ERROR,
    INTERNAL_ERROR_MESSAGE,
    PROVIDER_BAD_RESPONSE,
    PROVIDER_INVALID_CREDENTIALS,
)
from app.generation.captions import fit_caption, parse_caption
from app.images.compose import (
    LogoInput,
    LogoUnavailableError,
    compose_for_platform,
    decode_logo,
    request_size_for,
)
from app.images.output import GeneratedImage, ImagePipeline
from app.images.sanitize import UnsupportedImageTypeError
from app.prompts import PROMPT_VERSION
from app.prompts.builder import (
    build_caption_prompt,
    build_image_prompt,
    max_output_chars_for_platform,
)
from app.providers import ModelEntry, ProviderError, call_with_retry, error_body
from app.providers.base import CaptionRequest, ImageRequest, ProviderAdapter
from app.repositories.brand_assets import BrandAssetRepo
from app.repositories.generations import GenerationRepo, TerminalStatus
from app.schemas.brand_kits import LogoKind, Platform
from app.schemas.credentials import Provider

logger = logging.getLogger(__name__)


class GeneratedImageStorage(Protocol):
    """Private generated-images storage operations scoped to the owner."""

    async def upload(self, path: str, data: bytes, content_type: str) -> None: ...

    async def remove(self, paths: list[str]) -> None: ...


class UserGeneratedStorage:
    """``GeneratedImageStorage`` backed by ``UserDb.storage`` using the caller's JWT."""

    def __init__(self, db: UserDb) -> None:
        self._bucket = db.storage.from_("generated-images")

    async def upload(self, path: str, data: bytes, content_type: str) -> None:
        await self._bucket.upload(path, data, {"content-type": content_type, "x-upsert": "false"})

    async def remove(self, paths: list[str]) -> None:
        if paths:
            await self._bucket.remove(paths)


class LogoSource(Protocol):
    """Fetches a brand kit logo for an overlay, or None when it's gone or was replaced."""

    async def fetch(self, kit_id: UUID, kind: str, storage_path: str) -> bytes | None: ...


class UserLogoSource:
    """``LogoSource`` using the caller's JWT, so RLS applies to the row check and download.

    Returns None unless the kit still has a logo of ``kind`` at the snapshot's exact
    ``storage_path``: a logo removed or replaced since submit never silently changes the
    image (feature 011, research R8).
    """

    def __init__(self, db: UserDb, user_id: UUID) -> None:
        self._assets = BrandAssetRepo(db, user_id)
        self._bucket = db.storage.from_("brand-assets")

    async def fetch(self, kit_id: UUID, kind: str, storage_path: str) -> bytes | None:
        row = await self._assets.get(kit_id, LogoKind(kind))
        if row is None or str(row.get("storage_path")) != storage_path:
            return None
        try:
            data = await self._bucket.download(storage_path)
        except StorageApiError as exc:
            if str(exc.status) in {"400", "404"}:
                return None
            raise
        return bytes(data)


def _logo_missing_error(kind: str) -> dict[str, Any]:
    return {
        "code": BRAND_KIT_LOGO_MISSING,
        "message": BRAND_KIT_LOGO_MISSING_MESSAGE,
        "details": {"logo": kind},
    }


def _source_deleted_error() -> dict[str, Any]:
    return {
        "code": CONTENT_SOURCE_DELETED,
        "message": CONTENT_SOURCE_DELETED_MESSAGE,
        "details": {},
    }


def _is_source_deleted_db_error(exc: PostgrestAPIError) -> bool:
    code = exc.code or ""
    if code == "23503":
        return True
    if code == "P0001":
        msg = (exc.message or "").lower()
        return not msg.startswith("generation.")
    return False


MAX_ACTIVE_JOBS_PER_USER = 3


class JobRunner:
    """Owns in-process generation tasks for the FastAPI lifespan.

    It also holds per-user admission slots. ``start_generation`` counts a user's
    ``queued``/``running`` rows, but owners can write those rows' status themselves, so the
    database count alone can't bound provider work. A slot is held from just before
    admission until the job's task ends, and no client write can release it (012).
    """

    def __init__(self, max_active_per_user: int = MAX_ACTIVE_JOBS_PER_USER) -> None:
        self._tasks: dict[UUID, asyncio.Task[None]] = {}
        self._max_active_per_user = max_active_per_user
        self._slots: dict[UUID, int] = {}
        self._claims: set[UUID] = set()

    def try_claim(self, generation_id: UUID) -> bool:
        """Claim the right to run ``generation_id`` in this process; False if already claimed.

        The API claims a new row's id before admitting it and keeps the claim until the job's
        task ends, so a replay can tell an admitted-but-never-dispatched row (a lost response,
        or a direct ``start_generation`` call) from one this process is about to run.
        """
        if generation_id in self._claims:
            return False
        self._claims.add(generation_id)
        return True

    def is_claimed(self, generation_id: UUID) -> bool:
        """Return True if this process has claimed ``generation_id``."""
        return generation_id in self._claims

    def unclaim(self, generation_id: UUID) -> None:
        """Drop a claim that didn't become a task."""
        self._claims.discard(generation_id)

    def reserve(self, user_id: UUID) -> bool:
        """Take one of ``user_id``'s active-job slots, or return False if none is free."""
        held = self._slots.get(user_id, 0)
        if held >= self._max_active_per_user:
            return False
        self._slots[user_id] = held + 1
        return True

    def release(self, user_id: UUID) -> None:
        """Return a slot taken by ``reserve`` that didn't become a task."""
        held = self._slots.get(user_id, 0)
        if held <= 1:
            self._slots.pop(user_id, None)
        else:
            self._slots[user_id] = held - 1

    def active_count(self, user_id: UUID) -> int:
        """Return the number of slots ``user_id`` holds."""
        return self._slots.get(user_id, 0)

    def submit(
        self,
        generation_id: UUID,
        coro: Coroutine[Any, Any, None],
        *,
        user_id: UUID | None = None,
    ) -> asyncio.Task[None]:
        """Schedule ``coro`` as a tracked task and retain a strong reference until done.

        With ``user_id``, the task takes over a slot from ``reserve`` and frees it when it ends.
        """
        task = asyncio.create_task(coro, name=f"generation-{generation_id}")
        self._tasks[generation_id] = task
        task.add_done_callback(lambda done: self._on_done(generation_id, done, user_id))
        return task

    def _on_done(
        self,
        generation_id: UUID,
        task: asyncio.Task[None],
        user_id: UUID | None = None,
    ) -> None:
        if self._tasks.get(generation_id) is task:
            self._tasks.pop(generation_id, None)
        self._claims.discard(generation_id)
        if user_id is not None:
            self.release(user_id)
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            logger.error(
                "generation_job_failed generation_id=%s",
                generation_id,
                exc_info=(type(exc), exc, exc.__traceback__),
            )

    def has_task(self, generation_id: UUID) -> bool:
        """Return True if an unfinished task is currently tracked for ``generation_id``."""
        task = self._tasks.get(generation_id)
        return task is not None and not task.done()

    def cancel(self, generation_id: UUID) -> bool:
        """Request cancellation of the tracked task for ``generation_id``."""
        task = self._tasks.get(generation_id)
        if task is None or task.done():
            return False
        return task.cancel()

    async def shutdown(self, timeout: float = 10.0, cleanup_timeout: float = 2.0) -> None:
        """Drain, cancel, and clean up running tasks within a total of ``timeout`` seconds.

        Tasks get ``timeout`` minus the cleanup budget to finish normally. The rest are
        cancelled and get the remaining time to run their cleanup; any still running at
        the deadline are abandoned so shutdown never outlives the process grace period.
        """
        pending = [task for task in self._tasks.values() if not task.done()]
        if not pending:
            return
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        cleanup_budget = min(cleanup_timeout, timeout / 2)
        _done, still_pending = await asyncio.wait(pending, timeout=timeout - cleanup_budget)
        if not still_pending:
            return
        for task in still_pending:
            task.cancel()
        _done, abandoned = await asyncio.wait(
            still_pending, timeout=max(0.0, deadline - loop.time())
        )
        if abandoned:
            logger.warning("generation_jobs_abandoned_at_shutdown count=%d", len(abandoned))


async def _safe_remove(storage: GeneratedImageStorage, paths: list[str]) -> None:
    try:
        await storage.remove(paths)
    except Exception:
        logger.warning("Failed to remove discarded generated image(s)", exc_info=True)


async def _remove_unless_committed(
    repo: GenerationRepo,
    storage: GeneratedImageStorage,
    content_id: UUID,
    image_path: str,
) -> None:
    """Remove ``image_path`` only if no committed content row references it.

    If the check itself fails, keep the object: an orphaned file is recoverable,
    a content row whose image was deleted is not.
    """
    try:
        committed = await repo.content_exists(content_id)
    except Exception:
        logger.warning(
            "Could not confirm finish outcome; keeping generated image content_id=%s",
            content_id,
            exc_info=True,
        )
        return
    if not committed:
        await _safe_remove(storage, [image_path])


async def run_generation(
    gen: dict[str, Any],
    *,
    api_key: SecretStr,
    key_revision: UUID,
    adapter: ProviderAdapter,
    repo: GenerationRepo,
    storage: GeneratedImageStorage,
    credentials: Any,
    image_model_entry: ModelEntry | None = None,
    logo_source: LogoSource | None = None,
    image_pipeline: ImagePipeline | None = None,
) -> None:
    """Execute caption, optional image, and atomic persistence for one generation row.

    ``image_model_entry`` is the image model's catalog entry: with a ``size_step`` the provider
    is asked for exact pixels, otherwise (or when it's None) for the platform's aspect ratio.
    ``image_pipeline`` defaults to fitting the result to the platform size (feature 011).
    With a ``logo_overlay``, the logo is fetched through ``logo_source`` and checked before
    the provider call; if it's gone, replaced or undecodable the caption is saved and the
    job ends ``partially_succeeded`` with ``brand_kit.logo_missing``.

    Any unexpected exception (not cancellation) marks the row ``failed`` with
    ``internal.error`` so it never stays ``running`` until the 012 sweeper, then
    re-raises so ``JobRunner`` logs it.
    """
    gen_id = UUID(str(gen["id"]))
    try:
        await _run_generation_steps(
            gen,
            api_key=api_key,
            key_revision=key_revision,
            adapter=adapter,
            repo=repo,
            storage=storage,
            credentials=credentials,
            image_model_entry=image_model_entry,
            logo_source=logo_source,
            image_pipeline=image_pipeline,
        )
    except Exception:
        try:
            await repo.finish(
                gen_id,
                "failed",
                {"code": INTERNAL_ERROR, "message": INTERNAL_ERROR_MESSAGE, "details": {}},
                None,
            )
        except Exception:
            logger.warning("Failed to record failure for generation_id=%s", gen_id, exc_info=True)
        raise


async def _run_generation_steps(
    gen: dict[str, Any],
    *,
    api_key: SecretStr,
    key_revision: UUID,
    adapter: ProviderAdapter,
    repo: GenerationRepo,
    storage: GeneratedImageStorage,
    credentials: Any,
    image_model_entry: ModelEntry | None,
    logo_source: LogoSource | None,
    image_pipeline: ImagePipeline | None,
) -> None:
    gen_id = UUID(str(gen["id"]))
    user_id = UUID(str(gen["user_id"]))
    platform = Platform(str(gen["platform"]))
    provider = Provider(str(gen["provider"]))
    spec = PLATFORMS[platform]
    kit_snapshot = dict(gen["brand_kit_snapshot"])
    prompt_version = str(gen.get("prompt_version") or PROMPT_VERSION)
    regenerate_scope: str | None = gen.get("regenerate_scope")
    source_content_id_raw: str | None = (
        str(gen["source_content_id"]) if gen.get("source_content_id") is not None else None
    )
    run_caption = regenerate_scope != "image"
    run_image = gen["output"] == "caption_and_image" and regenerate_scope != "caption"

    if await repo.is_canceled(gen_id):
        return

    source: dict[str, Any] | None = None
    if regenerate_scope is not None:
        if source_content_id_raw is None:
            await repo.finish(gen_id, "failed", _source_deleted_error(), None)
            return
        source = await repo.source_for(UUID(source_content_id_raw))
        if source is None:
            await repo.finish(gen_id, "failed", _source_deleted_error(), None)
            return

    if run_caption:
        if not await repo.mark_running(gen_id, "caption"):
            return

        system_prompt, user_prompt = build_caption_prompt(gen, kit_snapshot, version=prompt_version)
        cap_req = CaptionRequest(
            model_id=str(gen["text_model"]),
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            max_output_chars=max_output_chars_for_platform(spec),
        )

        async def _caption_call(remaining_s: float) -> Any:
            raw_result = await adapter.generate_caption(api_key, cap_req, timeout_s=remaining_s)
            return parse_caption(raw_result.text)

        caption_started_at = datetime.now(UTC)
        try:
            parsed_caption = await call_with_retry(_caption_call, deadline_s=60.0)
        except ProviderError as err:
            if await repo.is_canceled(gen_id):
                return
            if err.code == PROVIDER_INVALID_CREDENTIALS:
                await credentials.mark_invalid(user_id, provider, key_revision, caption_started_at)
            await repo.finish(gen_id, "failed", error_body(err), None)
            return

        if await repo.is_canceled(gen_id):
            return

        fitted_caption = fit_caption(parsed_caption, spec, bool(gen["include_hashtags"]))
        caption_text = fitted_caption.caption
        original_caption_text = fitted_caption.caption
        hashtags = fitted_caption.hashtags
    else:
        assert source is not None
        caption_text = str(source["caption"])
        original_caption_text = str(source["original_caption"])
        hashtags = list(source.get("hashtags") or [])

    generated_img: GeneratedImage | None = None
    image_error: dict[str, Any] | None = None
    overlay: dict[str, Any] | None = gen.get("logo_overlay")
    logo_input: LogoInput | None = None
    if run_image:
        if not await repo.mark_running(gen_id, "image"):
            return
        if overlay:
            logo_input = await _load_overlay_logo(overlay, kit_snapshot, logo_source)
            if await repo.is_canceled(gen_id):
                return
            if logo_input is None:
                # Skip the provider call: the user isn't charged for an image we can't finish.
                image_error = _logo_missing_error(str(overlay["logo"]))

    if run_image and image_error is None:
        size_req = request_size_for(
            platform,
            aspect_ratios=(
                image_model_entry.aspect_ratios if image_model_entry else (spec.aspect_ratio,)
            ),
            size_step=image_model_entry.size_step if image_model_entry else None,
        )
        img_prompt = build_image_prompt(gen, kit_snapshot, spec.aspect_ratio)
        img_req = ImageRequest(
            model_id=str(gen["image_model"]),
            prompt=img_prompt,
            aspect_ratio=size_req.aspect_ratio,
            size=size_req.size,
        )
        pipeline: ImagePipeline = image_pipeline or partial(
            compose_for_platform, platform=platform, logo=logo_input
        )

        async def _image_call(remaining_s: float) -> Any:
            return await adapter.generate_image(api_key, img_req, timeout_s=remaining_s)

        image_started_at = datetime.now(UTC)
        try:
            img_result = await call_with_retry(_image_call, deadline_s=150.0)
            if await repo.is_canceled(gen_id):
                return
            generated_img = await anyio.to_thread.run_sync(pipeline, img_result.data)
        except ProviderError as err:
            if await repo.is_canceled(gen_id):
                return
            if err.code == PROVIDER_INVALID_CREDENTIALS:
                await credentials.mark_invalid(user_id, provider, key_revision, image_started_at)
            image_error = error_body(err)
        except UnsupportedImageTypeError as err:
            if await repo.is_canceled(gen_id):
                return
            image_error = error_body(ProviderError(PROVIDER_BAD_RESPONSE, detail=str(err)))
        except LogoUnavailableError:
            if await repo.is_canceled(gen_id):
                return
            image_error = _logo_missing_error(str(overlay["logo"]) if overlay else "")

    if regenerate_scope == "image" and image_error is not None:
        if await repo.is_canceled(gen_id):
            return
        await repo.finish(gen_id, "failed", image_error, None)
        return

    if await repo.is_canceled(gen_id):
        return
    if not await repo.mark_running(gen_id, "saving"):
        return

    if regenerate_scope == "image":
        # The image call can take minutes; keep any caption edit saved in the meantime.
        source = await repo.source_for(UUID(str(source_content_id_raw)))
        if source is None:
            await repo.finish(gen_id, "failed", _source_deleted_error(), None)
            return
        caption_text = str(source["caption"])
        original_caption_text = str(source["original_caption"])
        hashtags = list(source.get("hashtags") or [])

    content_id = uuid4()
    image_path: str | None = None
    image_width: int | None = None
    image_height: int | None = None
    uploaded_image_path: str | None = None
    finish_attempted = False
    finished = False
    try:
        if regenerate_scope == "caption":
            assert source is not None
            image_path = source.get("image_path")
            image_width = source.get("image_width")
            image_height = source.get("image_height")
        elif generated_img is not None:
            uploaded_image_path = f"{user_id}/{gen_id}/{content_id}.png"
            image_path = uploaded_image_path
            image_width = generated_img.width
            image_height = generated_img.height
            await storage.upload(uploaded_image_path, generated_img.png, "image/png")
            if await repo.is_canceled(gen_id):
                await _safe_remove(storage, [uploaded_image_path])
                return

        final_status: TerminalStatus = (
            "partially_succeeded" if image_error is not None else "succeeded"
        )
        content_payload: dict[str, Any] = {
            "id": str(content_id),
            "source_content_id": source_content_id_raw if regenerate_scope is not None else None,
            "caption": caption_text,
            "original_caption": original_caption_text,
            "hashtags": hashtags,
            "image_path": image_path,
            "image_width": image_width,
            "image_height": image_height,
            "is_favorite": False,
        }
        finish_attempted = True
        try:
            finished = await repo.finish(gen_id, final_status, image_error, content_payload)
        except PostgrestAPIError as exc:
            if regenerate_scope is not None and _is_source_deleted_db_error(exc):
                if uploaded_image_path is not None:
                    await _safe_remove(storage, [uploaded_image_path])
                await repo.finish(gen_id, "failed", _source_deleted_error(), None)
                finished = True
                return
            raise
        if not finished and uploaded_image_path is not None:
            # finish returned False: Postgres definitively refused, nothing references the image.
            await _safe_remove(storage, [uploaded_image_path])
    except BaseException:
        if not finished and uploaded_image_path is not None:
            if finish_attempted:
                # The finish outcome is unknown (lost reply or cancellation): it may have committed.
                await _remove_unless_committed(repo, storage, content_id, uploaded_image_path)
            else:
                await _safe_remove(storage, [uploaded_image_path])
        raise


async def _load_overlay_logo(
    overlay: dict[str, Any],
    kit_snapshot: dict[str, Any],
    logo_source: LogoSource | None,
) -> LogoInput | None:
    """Fetch and check the overlay's logo, or return None if it's unavailable.

    The kind must be in the submit-time snapshot, the kit must still hold that exact file,
    and the bytes must decode. Checking all of this before the provider call means a missing
    logo never costs the user an image generation.
    """
    kind = str(overlay["logo"])
    entry = next((logo for logo in kit_snapshot.get("logos", []) if logo.get("kind") == kind), None)
    if entry is None or logo_source is None:
        return None
    data = await logo_source.fetch(UUID(str(kit_snapshot["id"])), kind, str(entry["storage_path"]))
    if data is None:
        return None
    try:
        await anyio.to_thread.run_sync(decode_logo, data)
    except LogoUnavailableError:
        return None
    return LogoInput(data=data, position=overlay["position"])
