"""Opt-in live provider contract suite checking every catalog model (T029)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import cast

import pytest
from pydantic import AnyHttpUrl, SecretStr

from app.config import Settings
from app.providers import (
    ProviderAdapter,
    ProviderError,
    call_with_retry,
    close_http_client,
    get_adapter,
    open_http_client,
)
from app.providers.base import AspectRatio, CaptionRequest, ImageRequest, ImageResult
from app.providers.catalog import CATALOG_DIR, ModelEntry, ModelRegistry
from app.schemas.credentials import Provider
from app.schemas.models import ModelKind
from tests.live.report import LiveReportCollector, image_dimensions, ratio_ok

pytestmark = [pytest.mark.live, pytest.mark.anyio]

_CATALOG_ENTRIES = ModelRegistry.load(CATALOG_DIR / "models.toml", fake=False).all()


def _live_settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="development",
        supabase_url=AnyHttpUrl("http://127.0.0.1:54321"),
        supabase_anon_key=SecretStr("live-suite-placeholder"),
        supabase_service_role_key=SecretStr("live-suite-placeholder"),
        database_url=SecretStr("postgresql://postgres:postgres@127.0.0.1:54322/postgres"),
        cors_origins=["http://localhost:3000"],
        fake_providers=False,
        git_sha="live-suite",
    )


def _record_skipped(collector: LiveReportCollector, entry: ModelEntry) -> None:
    collector.record(entry.id, "verify", "skipped")
    if entry.kind == ModelKind.TEXT:
        collector.record(entry.id, "caption", "skipped")
    else:
        for ratio in entry.aspect_ratios:
            collector.record(entry.id, f"image:{ratio}", "skipped")


def _make_image_call(
    adapter: ProviderAdapter,
    key: SecretStr,
    req: ImageRequest,
) -> Callable[[float], Awaitable[ImageResult]]:
    async def _call(timeout_s: float) -> ImageResult:
        return await adapter.generate_image(key, req, timeout_s=timeout_s)

    return _call


@pytest.mark.parametrize("entry", _CATALOG_ENTRIES, ids=lambda e: e.id)
async def test_live_model_contract(
    entry: ModelEntry,
    live_keys: dict[Provider, SecretStr | None],
    live_report_collector: LiveReportCollector,
) -> None:
    """Verify credentials, caption, or image generation across all catalog models."""
    key = live_keys.get(entry.provider)
    if key is None:
        _record_skipped(live_report_collector, entry)
        pytest.skip(f"Missing contract key for provider {entry.provider.value}")

    settings = _live_settings()
    failures: list[str] = []

    await open_http_client()
    try:
        adapter = get_adapter(entry.provider, settings=settings)

        # 1. Verify credentials
        try:
            await call_with_retry(
                lambda t: adapter.verify_credentials(key, timeout_s=t),
                deadline_s=settings.verify_timeout_s,
            )
            live_report_collector.record(entry.id, "verify", "pass")
        except ProviderError as err:
            status = f"fail:{err.code}"
            live_report_collector.record(entry.id, "verify", status)
            failures.append(f"verify={status}")

        # 2. Capability checks
        if entry.kind == ModelKind.TEXT:
            req = CaptionRequest(
                model_id=entry.id,
                system_prompt="You write brief, crisp social media captions.",
                user_prompt="Write a one-sentence caption announcing a seasonal iced coffee.",
                max_output_chars=500,
            )
            try:
                res = await call_with_retry(
                    lambda t: adapter.generate_caption(key, req, timeout_s=t),
                    deadline_s=settings.caption_timeout_s,
                )
                if not res.text.strip():
                    status = "fail:empty"
                    failures.append("caption=fail:empty")
                elif len(res.text) > req.max_output_chars:
                    status = f"fail:len {len(res.text)}>{req.max_output_chars}"
                    failures.append(f"caption={status}")
                else:
                    status = "pass"
                live_report_collector.record(entry.id, "caption", status)
            except ProviderError as err:
                status = f"fail:{err.code}"
                live_report_collector.record(entry.id, "caption", status)
                failures.append(f"caption={status}")
        else:
            for ratio in entry.aspect_ratios:
                img_req = ImageRequest(
                    model_id=entry.id,
                    prompt="Minimalist studio photo of an iced coffee glass on oak wood.",
                    aspect_ratio=cast(AspectRatio, ratio),
                )
                check_key = f"image:{ratio}"
                try:
                    img_res = await call_with_retry(
                        _make_image_call(adapter, key, img_req),
                        deadline_s=settings.image_timeout_s,
                    )
                    width, height = image_dimensions(img_res.data)
                    actual = width / height
                    if ratio_ok(ratio, actual, entry.provider):
                        live_report_collector.record(entry.id, check_key, "pass")
                    else:
                        status = f"fail:ratio {actual:.2f} vs {ratio}"
                        live_report_collector.record(entry.id, check_key, status)
                        failures.append(f"{check_key}={status}")
                except (ProviderError, ValueError) as err:
                    code = err.code if isinstance(err, ProviderError) else str(err)
                    status = f"fail:{code}"
                    live_report_collector.record(entry.id, check_key, status)
                    failures.append(f"{check_key}={status}")
    finally:
        await close_http_client()

    if not failures:
        return
    message = f"Live contract failures for {entry.id}: {', '.join(failures)}"
    if not entry.enabled:
        # A disabled model is a candidate: its failure is recorded in the report (not
        # eligible) but must not turn the nightly run or the release gate red.
        pytest.xfail(message)
    pytest.fail(message)
