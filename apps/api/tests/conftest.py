"""Shared pytest configuration for API unit and integration suites."""

from __future__ import annotations

import re

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    """Register ``--live-report PATH`` for the live provider contract suite (tests/live)."""
    parser.addoption(
        "--live-report",
        action="store",
        default=None,
        help="Path to write the live provider contract JSON report.",
    )


# A marker name token in a `-m` expression, using pytest's identifier characters.
_LIVE_TOKEN = re.compile(r"(?<![\w:+\-.\[\]\\/])live(?![\w:+\-.\[\]\\/])")


def _live_selected(config: pytest.Config) -> bool:
    """True only when ``-m`` names the ``live`` marker AND, evaluated as pytest does,
    selects a live-only test.

    Naming the marker is required so that ordinary filters such as ``-m "not integration"``
    (which pytest also matches against live tests) never opt into billable calls.
    ``live``, ``live and not integration`` and ``live or not live`` opt in; ``not live``,
    ``integration`` and no ``-m`` don't. An expression that can't be evaluated never opts in.
    """
    markexpr = str(config.getoption("markexpr", "") or "").strip()
    if not markexpr or not _LIVE_TOKEN.search(markexpr):
        return False
    try:
        # Private, but it's the parser pytest itself uses for `-m` (pytest is pinned).
        from _pytest.mark.expression import Expression

        return bool(Expression.compile(markexpr).evaluate(lambda name, /, **_kw: name == "live"))
    except Exception:  # noqa: BLE001 - unknown syntax or API change: stay safe and skip
        return False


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
