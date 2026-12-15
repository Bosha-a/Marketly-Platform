"""Skip ``perf`` tests during default pytest runs unless explicitly targeted."""

from __future__ import annotations

import pytest

from tests.integration.conftest import (  # noqa: F401
    api,
    create_user,
    integration_settings,
    supabase_admin,
    user_a,
)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    args_text = " ".join(str(a) for a in config.invocation_params.args)
    markexpr = str(config.getoption("-m") or "")
    explicit = "perf" in markexpr or "perf" in args_text
    if explicit:
        return
    skip_perf = pytest.mark.skip(reason="perf tests skipped in default runs; target tests/perf/")
    for item in items:
        if "perf" in item.keywords:
            item.add_marker(skip_perf)
