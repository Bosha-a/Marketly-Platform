"""Model catalog endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.auth.deps import CurrentUser, get_current_user
from app.schemas.common import error_responses
from app.schemas.models import ModelsOut
from app.services.models import ModelRegistry, get_model_registry, list_enabled_models

router = APIRouter(prefix="/api/v1/models", tags=["models"])


@router.get("", response_model=ModelsOut, responses=error_responses(401, 422))
def list_models(
    response: Response,
    _user: Annotated[CurrentUser, Depends(get_current_user)],
    registry: Annotated[ModelRegistry, Depends(get_model_registry)],
) -> ModelsOut:
    """Return enabled AI models grouped by provider and kind."""
    response.headers["Cache-Control"] = "private, max-age=300"
    return list_enabled_models(registry)
