"""Content library and regeneration endpoints.

Ownership: Owning features must raise ``not_found("content")`` for resources belonging to
other users, and must never raise ``ApiError(403, ...)``.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Response

from app.generation.service import GenerationService, get_generation_service
from app.schemas.common import Page, PageParams, error_responses, idempotency_key
from app.schemas.content import (
    ContentFilters,
    ContentItemOut,
    ContentListItem,
    ContentPatch,
    RegenerateRequest,
)
from app.schemas.generations import GenerationOut
from app.services.content import ContentService, get_content_service, get_image_cleanup

router = APIRouter(prefix="/api/v1/content", tags=["content"])


@router.get(
    "",
    response_model=Page[ContentListItem],
    responses=error_responses(400, 401, 422),
)
async def list_content(
    params: Annotated[PageParams, Depends()],
    filters: Annotated[ContentFilters, Depends()],
    service: Annotated[ContentService, Depends(get_content_service)],
    image_cleanup: Annotated[Callable[[], Awaitable[None]], Depends(get_image_cleanup)],
    background: BackgroundTasks,
) -> Page[ContentListItem]:
    """List saved content items with cursor pagination and filters."""
    page = await service.list(filters, params)
    background.add_task(image_cleanup)
    return page


@router.get(
    "/{content_id}",
    response_model=ContentItemOut,
    responses=error_responses(401, 404),
)
async def get_content_item(
    content_id: UUID,
    service: Annotated[ContentService, Depends(get_content_service)],
) -> ContentItemOut:
    """Get a single content item detail."""
    return await service.get_detail(content_id)


@router.patch(
    "/{content_id}",
    response_model=ContentItemOut,
    responses=error_responses(400, 401, 404, 422),
)
async def patch_content_item(
    content_id: UUID,
    payload: ContentPatch,
    service: Annotated[ContentService, Depends(get_content_service)],
) -> ContentItemOut:
    """Edit caption, revert caption, or toggle favorite on a content item."""
    return await service.patch(content_id, payload)


@router.delete(
    "/{content_id}",
    status_code=204,
    response_class=Response,
    responses=error_responses(401, 404),
)
async def delete_content_item(
    content_id: UUID,
    service: Annotated[ContentService, Depends(get_content_service)],
    image_cleanup: Annotated[Callable[[], Awaitable[None]], Depends(get_image_cleanup)],
    background: BackgroundTasks,
) -> None:
    """Delete a content item."""
    await service.delete(content_id)
    background.add_task(image_cleanup)


@router.post(
    "/{content_id}/regenerate",
    status_code=202,
    response_model=GenerationOut,
    responses=error_responses(400, 401, 404, 409, 422, 429),
)
async def regenerate_content(
    content_id: UUID,
    payload: RegenerateRequest,
    response: Response,
    service: Annotated[GenerationService, Depends(get_generation_service)],
    idem_key: Annotated[str | None, Depends(idempotency_key)] = None,
) -> GenerationOut:
    """Regenerate caption, image, or both from an existing content item."""
    created, replayed = await service.regenerate(content_id, payload, idem_key)
    response.headers["Location"] = f"/api/v1/generations/{created.id}"
    if replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return created
