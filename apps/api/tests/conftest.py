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


@pytest.fixture
def anyio_backend() -> str:
    """Run @pytest.mark.anyio tests on asyncio only."""
    return "asyncio"
