"""Bounded retry policy with total-call deadline and jittered exponential backoff."""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import Awaitable, Callable

from app.errors import PROVIDER_TIMEOUT
from app.providers.errors import RETRIES, ProviderError

logger = logging.getLogger(__name__)


def _compute_delay(err: ProviderError, attempt: int, rand: Callable[[], float]) -> float:
    if err.retry_after is not None:
        return err.retry_after
    return float(min(8.0, 2**attempt) * (0.5 + rand()))


async def call_with_retry[T](
    fn: Callable[[float], Awaitable[T]],
    *,
    deadline_s: float,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    rand: Callable[[], float] = random.random,
) -> T:
    """Invoke ``fn(remaining_s)`` under ``deadline_s`` with class-based retries."""
    if deadline_s <= 0:
        raise ProviderError(PROVIDER_TIMEOUT, detail="non-positive call deadline")

    deadline = time.monotonic() + deadline_s
    timed_out = False

    try:
        async with asyncio.timeout(deadline_s):
            attempt = 0
            while True:
                # Cap at deadline_s: with a large monotonic clock value, float rounding in
                # (start + deadline_s) - now can exceed deadline_s by ~1e-12.
                remaining = min(deadline_s, deadline - time.monotonic())
                if remaining <= 0:
                    timed_out = True
                    break
                try:
                    return await fn(remaining)
                except ProviderError as err:
                    max_retries = RETRIES[err.code]
                    if attempt >= max_retries:
                        raise
                    delay = _compute_delay(err, attempt, rand)
                    remaining_after = deadline - time.monotonic()
                    if delay >= remaining_after:
                        raise
                    logger.warning(
                        "provider_retry code=%s attempt=%d",
                        err.code,
                        attempt + 1,
                    )
                    if delay > 0:
                        await sleep(delay)
                    attempt += 1
    except TimeoutError:
        timed_out = True

    if timed_out:
        raise ProviderError(PROVIDER_TIMEOUT, detail="call deadline exceeded")
    raise AssertionError("unreachable")  # pragma: no cover
