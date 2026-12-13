"""Model catalog application service and FastAPI dependency (T016)."""

from __future__ import annotations

from fastapi import Request

from app.providers import ModelRegistry, get_registry
from app.schemas.credentials import Provider
from app.schemas.models import ModelKind, ModelOut, ModelsOut

__all__ = ["ModelRegistry", "get_model_registry", "list_enabled_models"]


def get_model_registry(request: Request) -> ModelRegistry:
    """Resolve the process-cached ``ModelRegistry`` for the active app settings."""
    settings = getattr(request.app.state, "settings", None)
    return get_registry(settings)


def list_enabled_models(registry: ModelRegistry) -> ModelsOut:
    """Group enabled catalog entries by provider and kind, sorted by display name."""
    grouped: dict[Provider, dict[ModelKind, list[ModelOut]]] = {}
    for entry in registry.enabled():
        provider_bucket = grouped.setdefault(entry.provider, {})
        kind_list = provider_bucket.setdefault(entry.kind, [])
        kind_list.append(
            ModelOut(
                id=entry.id,
                provider=entry.provider,
                kind=entry.kind,
                display_name=entry.display_name,
                aspect_ratios=list(entry.aspect_ratios),
            )
        )

    for kind_map in grouped.values():
        for models in kind_map.values():
            models.sort(key=lambda item: item.display_name)

    return ModelsOut(providers=grouped)
