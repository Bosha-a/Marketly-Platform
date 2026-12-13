"""Shared pytest configuration for API unit and integration suites."""

from __future__ import annotations

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    """Register ``--live-report PATH`` for the live provider contract suite (tests/live)."""
    parser.addoption(
        "--live-report",
        action="store",
        default=None,
        help="Path to write the live provider contract JSON report.",
    )


def _live_selected(config: pytest.Config) -> bool:
    markexpr = str(config.getoption("markexpr", "") or "")
    return "live" in markexpr and "not live" not in markexpr


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip ``live`` tests unless they were selected explicitly with ``-m live``.

    They call real providers with the CONTRACT_* keys and are billable, so a plain
    ``pytest`` run must never reach them, even when those keys are exported in the shell.
    """
    if _live_selected(config):
        return
    skip_live = pytest.mark.skip(reason="live provider test: opt in with `pytest -m live`")
    for item in items:
        if item.get_closest_marker("live") is not None:
            item.add_marker(skip_live)


@pytest.fixture
def anyio_backend() -> str:
    """Run @pytest.mark.anyio tests on asyncio only."""
    return "asyncio"
