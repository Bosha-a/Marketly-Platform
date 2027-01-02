"""Provider credential endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from app.auth.deps import CurrentUser, get_current_user
from app.schemas.common import error_responses
from app.schemas.credentials import CredentialPut, CredentialsOut, CredentialStatus, Provider
from app.services.credentials.service import CredentialsService

router = APIRouter(prefix="/api/v1/credentials", tags=["credentials"])


def _get_service(request: Request) -> CredentialsService:
    return CredentialsService(request.app.state.settings)


@router.get("", response_model=CredentialsOut, responses=error_responses(401))
async def list_credentials(
    user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CredentialsService, Depends(_get_service)],
) -> CredentialsOut:
    """List credential statuses across supported providers."""
    return CredentialsOut(items=await service.list_status(user.id))


@router.put(
    "/{provider}",
    response_model=CredentialStatus,
    responses=error_responses(400, 401, 404, 422, 429, 502),
)
async def put_credential(
    provider: Provider,
    payload: CredentialPut,
    user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CredentialsService, Depends(_get_service)],
) -> CredentialStatus:
    """Store and verify a provider API key."""
    return await service.save(user.id, provider, payload.api_key)


@router.post(
    "/{provider}/verify",
    response_model=CredentialStatus,
    responses=error_responses(401, 404, 409, 429, 502),
)
async def verify_credential(
    provider: Provider,
    user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CredentialsService, Depends(_get_service)],
) -> CredentialStatus:
    """Verify an existing stored provider API key."""
    return await service.verify(user.id, provider)


@router.delete(
    "/{provider}",
    status_code=204,
    response_class=Response,
    responses=error_responses(401, 404),
)
async def delete_credential(
    provider: Provider,
    user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[CredentialsService, Depends(_get_service)],
) -> None:
    """Delete a stored provider API key."""
    await service.remove(user.id, provider)
