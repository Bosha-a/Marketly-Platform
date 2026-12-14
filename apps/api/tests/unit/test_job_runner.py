"""Unit tests for the in-process JobRunner (T007)."""

from __future__ import annotations

import asyncio
import logging
from uuid import uuid4

import pytest

from app.generation.runner import JobRunner
from app.logging import RedactingFilter

pytestmark = pytest.mark.anyio


async def test_submit_holds_strong_reference_until_done() -> None:
    runner = JobRunner()
    gen_id = uuid4()
    gate = asyncio.Event()
    finished = False

    async def _job() -> None:
        nonlocal finished
        await gate.wait()
        finished = True

    task = runner.submit(gen_id, _job())
    assert runner.has_task(gen_id)
    await asyncio.sleep(0)
    assert not task.done()

    gate.set()
    await task
    await asyncio.sleep(0)
    assert finished is True
    assert not runner.has_task(gen_id)


async def test_submit_logs_exception_through_redacting_logger(
    caplog: pytest.LogCaptureFixture,
) -> None:
    runner = JobRunner()
    gen_id = uuid4()
    secret = "sk-proj-SECRETKEY1234567890"
    runner_logger = logging.getLogger("app.generation.runner")
    redactor = RedactingFilter()
    runner_logger.addFilter(redactor)

    async def _boom() -> None:
        raise RuntimeError(f"upstream failed with {secret}")

    try:
        with caplog.at_level(logging.ERROR, logger="app.generation.runner"):
            task = runner.submit(gen_id, _boom())
            await asyncio.gather(task, return_exceptions=True)
            await asyncio.sleep(0)
    finally:
        runner_logger.removeFilter(redactor)

    assert len(caplog.records) == 1
    assert secret not in caplog.text
    assert str(gen_id) in caplog.text


async def test_cancel_cancels_only_target_task() -> None:
    runner = JobRunner()
    id_a = uuid4()
    id_b = uuid4()
    release_b = asyncio.Event()

    async def _wait_forever() -> None:
        await asyncio.Future()

    async def _wait_b() -> None:
        await release_b.wait()

    task_a = runner.submit(id_a, _wait_forever())
    task_b = runner.submit(id_b, _wait_b())
    await asyncio.sleep(0)

    assert runner.cancel(id_a) is True
    await asyncio.gather(task_a, return_exceptions=True)
    await asyncio.sleep(0)

    assert task_a.cancelled()
    assert not task_b.done()
    assert runner.cancel(uuid4()) is False

    release_b.set()
    await task_b
    await runner.shutdown(timeout=1.0)


async def test_shutdown_waits_then_cancels_remaining() -> None:
    runner = JobRunner()
    quick_id = uuid4()
    stuck_id = uuid4()
    quick_done = False

    async def _quick() -> None:
        nonlocal quick_done
        await asyncio.sleep(0.02)
        quick_done = True

    async def _stuck() -> None:
        await asyncio.sleep(10.0)

    runner.submit(quick_id, _quick())
    stuck_task = runner.submit(stuck_id, _stuck())

    await runner.shutdown(timeout=0.1)

    assert quick_done is True
    assert stuck_task.cancelled()
    assert not runner.has_task(quick_id)
    assert not runner.has_task(stuck_id)


async def test_shutdown_bounds_cancellation_cleanup_by_total_deadline() -> None:
    runner = JobRunner()
    cleaned = False

    async def _quick_cleanup() -> None:
        nonlocal cleaned
        try:
            await asyncio.sleep(10.0)
        except asyncio.CancelledError:
            await asyncio.sleep(0.01)
            cleaned = True
            raise

    async def _hanging_cleanup() -> None:
        try:
            await asyncio.sleep(10.0)
        except asyncio.CancelledError:
            await asyncio.sleep(10.0)

    quick = runner.submit(uuid4(), _quick_cleanup())
    hanging = runner.submit(uuid4(), _hanging_cleanup())

    loop = asyncio.get_running_loop()
    started = loop.time()
    await runner.shutdown(timeout=0.3, cleanup_timeout=0.1)
    elapsed = loop.time() - started

    assert elapsed < 0.6
    assert cleaned is True
    assert quick.cancelled()
    assert not hanging.done()
    hanging.cancel()


async def test_reserve_limits_active_jobs_per_user_and_releases_when_task_ends() -> None:
    runner = JobRunner()
    user, other = uuid4(), uuid4()
    gate = asyncio.Event()

    async def _job() -> None:
        await gate.wait()

    for _ in range(3):
        assert runner.reserve(user)
        runner.submit(uuid4(), _job(), user_id=user)
    # The fourth is refused while the three provider calls are still pending, whatever the
    # database rows say; other users are unaffected.
    assert not runner.reserve(user)
    assert runner.reserve(other)
    runner.release(other)

    gate.set()
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert runner.active_count(user) == 0
    assert runner.reserve(user)


async def test_release_frees_a_reservation_that_never_became_a_task() -> None:
    runner = JobRunner()
    user = uuid4()
    for _ in range(3):
        assert runner.reserve(user)
    runner.release(user)
    assert runner.active_count(user) == 2
    assert runner.reserve(user)


async def test_cancelled_task_releases_its_slot() -> None:
    runner = JobRunner()
    user = uuid4()
    gen_id = uuid4()

    async def _job() -> None:
        await asyncio.Event().wait()

    assert runner.reserve(user)
    task = runner.submit(gen_id, _job(), user_id=user)
    await asyncio.sleep(0)
    runner.cancel(gen_id)
    with pytest.raises(asyncio.CancelledError):
        await task
    assert runner.active_count(user) == 0


async def test_claim_is_exclusive_and_dropped_when_the_task_ends() -> None:
    runner = JobRunner()
    gen_id = uuid4()

    async def _job() -> None:
        return None

    assert runner.try_claim(gen_id)
    assert not runner.try_claim(gen_id)
    assert runner.is_claimed(gen_id)
    task = runner.submit(gen_id, _job())
    await task
    await asyncio.sleep(0)
    assert not runner.is_claimed(gen_id)
