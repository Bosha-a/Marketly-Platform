"""AST and source layering guard confining provider internals to app/providers/ (T032)."""

from __future__ import annotations

import ast
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[3] / "app"

_FORBIDDEN_STRINGS = (
    "generativelanguage.googleapis.com",
    "api.openai.com",
    "GeminiAdapter",
    "OpenAIAdapter",
)
_FORBIDDEN_ADAPTER_CLASSES = {"GeminiAdapter", "OpenAIAdapter", "FakeAdapter"}
_ALLOWED_PUBLIC_EXPORTS = {
    "ProviderAdapter",
    "CaptionRequest",
    "CaptionResult",
    "ImageRequest",
    "ImageResult",
    "Usage",
    "ProviderError",
    "ProviderErrorCode",
    "error_body",
    "to_api_error",
    "call_with_retry",
    "get_adapter",
    "CatalogError",
    "ModelEntry",
    "ModelRegistry",
    "Selection",
    "get_registry",
}
_LIFESPAN_EXPORTS = {"open_http_client", "close_http_client", "get_registry", "get_adapter"}


def scan_provider_layering(source: str, rel_path: str) -> list[str]:
    """Scan one Python module under app/ for provider layering boundary violations."""
    if rel_path.startswith("app/providers/"):
        return []

    violations: list[str] = []
    for lineno, line in enumerate(source.splitlines(), start=1):
        for forbidden in _FORBIDDEN_STRINGS:
            if forbidden in line:
                violations.append(
                    f"{rel_path}:{lineno}: forbidden provider reference {forbidden!r}"
                )

    tree = ast.parse(source, filename=rel_path)
    in_services = rel_path.startswith(("app/services/", "app/generation/"))
    in_main = rel_path == "app/main.py"

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if (
                    alias.name == "app.providers" or alias.name.startswith("app.providers.")
                ) and not in_services:
                    violations.append(f"{rel_path}:{node.lineno}: forbidden import of {alias.name}")
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            mod = node.module
            if mod == "app.providers" or mod.startswith("app.providers."):
                if not (in_services or in_main):
                    violations.append(f"{rel_path}:{node.lineno}: forbidden import from {mod}")
                    continue
                for alias in node.names:
                    if alias.name in _FORBIDDEN_ADAPTER_CLASSES:
                        violations.append(
                            f"{rel_path}:{node.lineno}: forbidden adapter import {alias.name}"
                        )
                    elif in_main and alias.name not in _LIFESPAN_EXPORTS:
                        violations.append(
                            f"{rel_path}:{node.lineno}: app.main may import only lifecycle helpers"
                        )
                    elif in_services and alias.name not in _ALLOWED_PUBLIC_EXPORTS:
                        violations.append(
                            f"{rel_path}:{node.lineno}: {alias.name} is outside public contract"
                        )

    return violations


def test_app_respects_provider_layering_fr_001_fr_002() -> None:
    """FR-001, FR-002: Only app/providers/ may hold concrete provider URLs or classes."""
    violations: list[str] = []
    for py_file in sorted(APP_ROOT.rglob("*.py")):
        rel_path = py_file.relative_to(APP_ROOT.parent).as_posix()
        violations.extend(scan_provider_layering(py_file.read_text(encoding="utf-8"), rel_path))
    assert violations == [], "Provider layering violations:\n" + "\n".join(violations)


def test_layering_scanner_catches_synthetic_offenders() -> None:
    """Self-check: scanner detects concrete adapter imports and provider URLs outside providers."""
    v1 = scan_provider_layering(
        "from app.providers.openai import OpenAIAdapter\n",
        "app/services/generations.py",
    )
    assert v1
    v2 = scan_provider_layering(
        'url = "https://generativelanguage.googleapis.com/v1beta/models"\n',
        "app/routers/models.py",
    )
    assert v2
    v3 = scan_provider_layering(
        "from app.providers import get_adapter\n",
        "app/routers/credentials.py",
    )
    assert v3
