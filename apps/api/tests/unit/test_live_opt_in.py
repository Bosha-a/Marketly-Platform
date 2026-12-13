"""Live provider tests run only when selected explicitly with ``-m live``."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

import pytest

from tests.conftest import pytest_collection_modifyitems


class _Item:
    def __init__(self, *, live: bool) -> None:
        self._live = live
        self.added: list[Any] = []

    def get_closest_marker(self, name: str) -> object | None:
        return object() if (name == "live" and self._live) else None

    def add_marker(self, marker: Any) -> None:
        self.added.append(marker)


def _run(markexpr: str) -> tuple[_Item, _Item]:
    live, plain = _Item(live=True), _Item(live=False)
    config = SimpleNamespace(getoption=lambda name, default=None: markexpr)
    pytest_collection_modifyitems(
        cast(pytest.Config, config), cast(list[pytest.Item], [live, plain])
    )
    return live, plain


@pytest.mark.parametrize(
    "markexpr",
    [
        "",
        "not integration",
        "not live",
        "not live and not integration",
        "integration",
        "live and",
        "alive",
        "not-live-ish",
    ],
)
def test_live_tests_are_skipped_unless_selected(markexpr: str) -> None:
    live, plain = _run(markexpr)
    assert [m.name for m in live.added] == ["skip"]
    assert plain.added == []


@pytest.mark.parametrize(
    "markexpr", ["live", "live and not integration", "live or not live", "(live)"]
)
def test_dash_m_live_runs_live_tests(markexpr: str) -> None:
    live, _ = _run(markexpr)
    assert live.added == []
