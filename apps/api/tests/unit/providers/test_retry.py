"""Unit tests for call_with_retry call counts, backoff math, recovery, and deadlines."""

from __future__ import annotations

import asyncio
import time

import pytest

from app.providers.errors import ProviderError, ProviderErrorCode
from app.providers.retry import call_with_retry

pytestmark = pytest.mark.anyio


async def test_retry_counts_and_backoff_delays() -> None:
    calls = 0
    sleeps: list[float] = []

    async def _sleep(delay: float) -> None:
        sleeps.append(delay)

    async def _always_unavailable(timeout_s: float) -> str:
        nonlocal calls
        _ = timeout_s
        calls += 1
        raise ProviderError("provider.unavailable")

    with pytest.raises(ProviderError) as exc_unavail:
        await call_with_retry(
            _always_unavailable,
            deadline_s=30.0,
            sleep=_sleep,
            rand=lambda: 0.25,
        )
    assert exc_unavail.value.code == "provider.unavailable"
    assert calls == 3
    # min(8, 2**n) * (0.5 + 0.25) -> 1*0.75=0.75, 2*0.75=1.5
    assert sleeps == [0.75, 1.5]

    bad_calls = 0

    async def _always_bad(timeout_s: float) -> str:
        nonlocal bad_calls
        _ = timeout_s
        bad_calls += 1
        raise ProviderError("provider.bad_response")

    with pytest.raises(ProviderError) as exc_bad:
        await call_with_retry(_always_bad, deadline_s=30.0, sleep=_sleep, rand=lambda: 0.5)
    assert exc_bad.value.code == "provider.bad_response"
    assert bad_calls == 2


async def test_retry_rate_limited_honours_retry_after() -> None:
    attempts = 0
    sleeps: list[float] = []

    async def _sleep(delay: float) -> None:
        sleeps.append(delay)

    async def _fn(timeout_s: float) -> str:
        nonlocal attempts
        _ = timeout_s
        attempts += 1
        if attempts == 1:
            raise ProviderError("provider.rate_limited", retry_after=7.0)
        return "ok"

    result = await call_with_retry(_fn, deadline_s=30.0, sleep=_sleep, rand=lambda: 0.5)
    assert result == "ok"
    assert attempts == 2
    assert sleeps == [7.0]


@pytest.mark.parametrize(
    "permanent_code",
    [
        "provider.invalid_credentials",
        "provider.quota_exceeded",
        "provider.content_blocked",
        "provider.model_unavailable",
    ],
)
async def test_permanent_errors_never_retry(permanent_code: ProviderErrorCode) -> None:
    attempts = 0

    async def _fn(timeout_s: float) -> str:
        nonlocal attempts
        _ = timeout_s
        attempts += 1
        raise ProviderError(permanent_code)

    async def _no_sleep(delay: float) -> None:
        raise AssertionError(f"Should not sleep on {permanent_code}, got {delay}")

    with pytest.raises(ProviderError) as exc_info:
        await call_with_retry(_fn, deadline_s=30.0, sleep=_no_sleep)
    assert exc_info.value.code == permanent_code
    assert attempts == 1


@pytest.mark.parametrize(
    "transient_code",
    ["provider.rate_limited", "provider.timeout", "provider.unavailable"],
)
@pytest.mark.parametrize("fail_count", [1, 2])
async def test_transient_recovery_within_retry_window(
    transient_code: ProviderErrorCode,
    fail_count: int,
) -> None:
    attempts = 0

    async def _no_sleep(delay: float) -> None:
        _ = delay

    async def _fn(timeout_s: float) -> str:
        nonlocal attempts
        _ = timeout_s
        attempts += 1
        if attempts <= fail_count:
            raise ProviderError(transient_code)
        return "recovered"

    result = await call_with_retry(_fn, deadline_s=30.0, sleep=_no_sleep, rand=lambda: 0.5)
    assert result == "recovered"
    assert attempts == fail_count + 1


async def test_hung_call_reports_timeout_within_deadline() -> None:
    never = asyncio.Event()

    async def _hung(timeout_s: float) -> str:
        _ = timeout_s
        await never.wait()
        return "unreachable"

    start = time.monotonic()
    with pytest.raises(ProviderError) as exc_info:
        await call_with_retry(_hung, deadline_s=0.3)
    elapsed = time.monotonic() - start
    assert exc_info.value.code == "provider.timeout"
    assert elapsed < 5.3


async def test_retry_after_exceeding_remaining_budget_skips_retry_and_passes_budget() -> None:
    observed_timeouts: list[float] = []

    async def _fn(timeout_s: float) -> str:
        observed_timeouts.append(timeout_s)
        raise ProviderError("provider.rate_limited", retry_after=10.0)

    async def _no_sleep(delay: float) -> None:
        raise AssertionError(f"Should not sleep past budget, got {delay}")

    with pytest.raises(ProviderError) as exc_info:
        await call_with_retry(_fn, deadline_s=0.2, sleep=_no_sleep)
    assert exc_info.value.code == "provider.rate_limited"
    assert len(observed_timeouts) == 1
    assert 0.0 < observed_timeouts[0] <= 0.2
