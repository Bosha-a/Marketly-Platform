"""Brand Kit and logo asset endpoints.

Ownership: Owning features must raise ``not_found("brand_kit")`` or ``not_found("logo")``
for resources belonging to other users, and must never raise ``ApiError(403, ...)``.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Response, UploadFile

from app.auth.deps import CurrentUser, get_current_user
from app.schemas.brand_kits import (
    BrandKitCreate,
    BrandKitOut,
    BrandKitUpdate,
    LogoKind,
    LogoOut,
)
from app.schemas.common import Page, PageParams, error_responses
from app.services.brand_kits import BrandKitService, get_brand_kit_service

router = APIRouter(prefix="/api/v1/brand-kits", tags=["brand-kits"])


@router.get(
    "",
    response_model=Page[BrandKitOut],
    responses=error_responses(400, 401, 422),
)
async def list_brand_kits(
    params: Annotated[PageParams, Depends()],
    _user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[BrandKitService, Depends(get_brand_kit_service)],
) -> Page[BrandKitOut]:
    """List the caller's Brand Kits with cursor pagination."""
    return await service.list(params)


@router.post(
    "",
    status_code=201,
    response_model=BrandKitOut,
    responses=error_responses(400, 401, 409, 422),
)
async def create_brand_kit(
    payload: BrandKitCreate,
    _user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[BrandKitService, Depends(get_brand_kit_service)],
) -> BrandKitOut:
    """Create a new Brand Kit."""
    return await service.create(payload)


@router.get(
    "/{brand_kit_id}",
    response_model=BrandKitOut,
    responses=error_responses(401, 404),
)
async def get_brand_kit(
    brand_kit_id: UUID,
    _user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[BrandKitService, Depends(get_brand_kit_service)],
) -> BrandKitOut:
    """Get a single Brand Kit by ID."""
    return await service.get(brand_kit_id)


@router.patch(
    "/{brand_kit_id}",
    response_model=BrandKitOut,
    responses=error_responses(400, 401, 404, 409, 422),
)
async def update_brand_kit(
    brand_kit_id: UUID,
    payload: BrandKitUpdate,
    _user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[BrandKitService, Depends(get_brand_kit_service)],
) -> BrandKitOut:
    """Update a Brand Kit."""
    return await service.update(brand_kit_id, payload)


@router.delete(
    "/{brand_kit_id}",
    status_code=204,
    response_class=Response,
    responses=error_responses(401, 404),
)
async def delete_brand_kit(
    brand_kit_id: UUID,
    _user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[BrandKitService, Depends(get_brand_kit_service)],
) -> None:
    """Delete a Brand Kit."""
    await service.delete(brand_kit_id)


@router.put(
    "/{brand_kit_id}/logos/{logo_kind}",
    response_model=LogoOut,
    responses=error_responses(400, 401, 404, 413, 415, 422),
)
async def put_brand_kit_logo(
    brand_kit_id: UUID,
    logo_kind: LogoKind,
    file: Annotated[UploadFile, File()],
    _user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[BrandKitService, Depends(get_brand_kit_service)],
) -> LogoOut:
    """Upload or replace a Brand Kit logo asset."""
    return await service.put_logo(brand_kit_id, logo_kind, file)


@router.delete(
    "/{brand_kit_id}/logos/{logo_kind}",
    status_code=204,
    response_class=Response,
    responses=error_responses(401, 404),
)
async def delete_brand_kit_logo(
    brand_kit_id: UUID,
    logo_kind: LogoKind,
    _user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[BrandKitService, Depends(get_brand_kit_service)],
) -> None:
    """Delete a Brand Kit logo asset."""
    await service.delete_logo(brand_kit_id, logo_kind)
