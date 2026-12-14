"""Post generation endpoints.

Ownership: Owning features must raise ``not_found("generation")`` (or ``not_found("brand_kit")``)
for resources belonging to other users, and must never raise ``ApiError(403, ...)``.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response

from app.generation.service import GenerationService, get_generation_service
from app.schemas.common import error_responses, idempotency_key
from app.schemas.generations import GenerationCreate, GenerationOut

router = APIRouter(prefix="/api/v1/generations", tags=["generations"])


@router.post(
    "",
    status_code=202,
    response_model=GenerationOut,
    responses=error_responses(400, 401, 404, 409, 422, 429),
)
async def create_generation(
    payload: GenerationCreate,
    response: Response,
    service: Annotated[GenerationService, Depends(get_generation_service)],
    idem_key: Annotated[str | None, Depends(idempotency_key)] = None,
) -> GenerationOut:
    """Start an asynchronous post generation job."""
    created, replayed = await service.start(payload, idem_key)
    response.headers["Location"] = f"/api/v1/generations/{created.id}"
    if replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return created


@router.get(
    "/{generation_id}",
    response_model=GenerationOut,
    responses=error_responses(401, 404),
)
async def get_generation(
    generation_id: UUID,
    response: Response,
    service: Annotated[GenerationService, Depends(get_generation_service)],
) -> GenerationOut:
    """Poll the status of a post generation job."""
    response.headers["Cache-Control"] = "no-store"
    return await service.get(generation_id)


@router.post(
    "/{generation_id}/cancel",
    response_model=GenerationOut,
    responses=error_responses(401, 404, 409),
)
async def cancel_generation(
    generation_id: UUID,
    service: Annotated[GenerationService, Depends(get_generation_service)],
) -> GenerationOut:
    """Cancel an in-progress post generation job."""
    return await service.cancel(generation_id)
