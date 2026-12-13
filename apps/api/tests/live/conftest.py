"""Fixtures for the opt-in live provider contract suite (T027).

``--live-report`` is registered in ``tests/conftest.py``: pytest only reliably honours
``pytest_addoption`` in the root conftest, not in sub-directory conftests.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from pydantic import SecretStr

from app.logging import install_redaction, register_secret
from app.providers.catalog import CATALOG_DIR, ModelRegistry
from app.schemas.credentials import Provider
from tests.live.report import LiveReportCollector

_KEY_ENV_VARS: dict[Provider, str] = {
    Provider.GEMINI: "CONTRACT_GEMINI_KEY",
    Provider.OPENAI: "CONTRACT_OPENAI_KEY",
}


@pytest.fixture(scope="session")
def live_keys() -> dict[Provider, SecretStr | None]:
    """Read provider contract test keys as ``SecretStr`` and register them for redaction."""
    install_redaction()
    result: dict[Provider, SecretStr | None] = {}
    for provider, env_var in _KEY_ENV_VARS.items():
        raw = os.environ.get(env_var, "").strip()
        if raw:
            register_secret(raw)
            result[provider] = SecretStr(raw)
        else:
            result[provider] = None
    return result


@pytest.fixture(scope="session")
def live_report_collector(request: pytest.FixtureRequest) -> Iterator[LiveReportCollector]:
    """Collect per-model outcomes and write ``--live-report`` at session end."""
    entries = ModelRegistry.load(CATALOG_DIR / "models.toml", fake=False).all()
    collector = LiveReportCollector(entries)
    yield collector

    report_opt = request.config.getoption("--live-report")
    if report_opt:
        out_path = Path(str(report_opt))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        payload = collector.build_payload()
        out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
