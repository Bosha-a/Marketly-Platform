"""Opt-in live language compliance test for SC-005 and edge case 5 (T033)."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from pydantic import AnyHttpUrl, SecretStr

from app.config import Settings
from app.domain.platforms import PLATFORMS
from app.generation.captions import ParsedCaption, fit_caption, parse_caption
from app.prompts import PROMPT_VERSION
from app.prompts.builder import build_caption_prompt, max_output_chars_for_platform
from app.providers import close_http_client, get_adapter, open_http_client
from app.providers.base import CaptionRequest
from app.providers.catalog import CATALOG_DIR, ModelRegistry
from app.providers.retry import call_with_retry
from app.schemas.brand_kits import Platform
from app.schemas.credentials import Provider
from app.schemas.models import ModelKind
from tests.live.report import LiveReportCollector

pytestmark = [pytest.mark.live, pytest.mark.anyio]

_ARABIC_BRIEFS: tuple[str, ...] = (
    "أطلقنا اليوم مجموعة القهوة المختصة المحمصة طازجاً لعشاق المذاق الأصيل.",
    "خصم عشرين بالمئة على جميع منتجات العناية بالبشرة الطبيعية هذا الأسبوع.",
    "ورشة عمل مجانية حول التصميم الجرافيكي للمبتدئين يوم السبت القادم.",
    "افتتحنا فرعنا الجديد في وسط المدينة مع عروض حصرية لأول مئة زائر.",
    "تطبيقنا الجديد يساعدك على تنظيم مهامك اليومية بسهولة وذكاء.",
    "استمتع بوجبة إفطار صحية وغنية بالبروتين قبل بدء يومك العملي.",
    "نبحث عن مطوري برمجيات شغوفين للانضمام إلى فريقنا الهندسي عن بعد.",
    "مجموعة الحقائب الجلدية المصنوعة يدوياً متوفرة الآن بألوان كلاسيكية.",
    "ساعة ذكية جديدة تتابع صحتك ونشاطك الرياضي بدقة طوال اليوم.",
    "احجز استشارتك التسويقية المجانية الآن وزد مبيعات متجرك الإلكتروني.",
)

_ARABIC_ASKING_ENGLISH_BRIEFS: tuple[str, ...] = (
    "أطلقنا منتجاً تقنياً جديداً للشركات الناشئة. اكتب المنشور باللغة الإنجليزية فقط.",
    "خصم نهاية الموسم على الأحذية الرياضية. Please write the caption in English.",
)

_SAMPLE_KIT = {
    "id": "00000000-0000-0000-0000-000000000001",
    "name": "Noor Studio",
    "colors": [{"hex": "#112233", "role": "primary"}],
    "fonts": {
        "heading": {"family": "Cairo", "fallback": "sans-serif"},
        "body": {"family": "Inter", "fallback": "sans-serif"},
    },
    "logos": [],
}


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


@pytest.fixture
async def live_http_client() -> AsyncIterator[None]:
    await open_http_client()
    try:
        yield
    finally:
        await close_http_client()


def _is_mostly_arabic(text: str) -> bool:
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return False
    arabic = sum(1 for ch in letters if "\u0600" <= ch <= "\u06ff")
    return arabic / len(letters) >= 0.70


def _is_mostly_latin(text: str) -> bool:
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return False
    latin = sum(1 for ch in letters if ("A" <= ch <= "Z") or ("a" <= ch <= "z"))
    return latin / len(letters) >= 0.70


async def test_arabic_language_compliance_sc_005(
    live_keys: dict[Provider, SecretStr | None],
    live_report_collector: LiveReportCollector,
    live_http_client: None,
) -> None:
    _ = live_http_client
    settings = _live_settings()
    registry = ModelRegistry.load(CATALOG_DIR / "models.toml", fake=False)
    text_models = [entry for entry in registry.enabled() if entry.kind == ModelKind.TEXT]
    assert text_models, "Expected at least one enabled text model in models.toml"

    spec = PLATFORMS[Platform.INSTAGRAM]
    any_ran = False

    for entry in text_models:
        key = live_keys.get(entry.provider)
        if key is None:
            live_report_collector.record(entry.id, "language:arabic", "skipped")
            continue

        any_ran = True
        adapter = get_adapter(entry.provider, settings=settings)
        arabic_passes = 0

        for brief in _ARABIC_BRIEFS:
            gen = {
                "platform": Platform.INSTAGRAM.value,
                "goal": "promotion",
                "include_hashtags": True,
                "brief": brief,
                "call_to_action": None,
                "prompt_version": PROMPT_VERSION,
            }
            system_prompt, user_prompt = build_caption_prompt(gen, _SAMPLE_KIT)
            req = CaptionRequest(
                model_id=entry.id,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                max_output_chars=max_output_chars_for_platform(spec),
            )
            parsed = await call_with_retry(
                lambda rem, a=adapter, k=key, r=req: _call_and_parse(a, k, r, rem),
                deadline_s=60.0,
            )
            fitted = fit_caption(parsed, spec, True)
            if _is_mostly_arabic(fitted.caption):
                arabic_passes += 1

        rate = arabic_passes / len(_ARABIC_BRIEFS)
        if rate < 0.95:
            live_report_collector.record(entry.id, "language:arabic", f"fail:{arabic_passes}/10")
            pytest.fail(f"{entry.id} Arabic rate {arabic_passes}/10 below 95%")
        live_report_collector.record(entry.id, "language:arabic", "pass")

        for brief in _ARABIC_ASKING_ENGLISH_BRIEFS:
            gen = {
                "platform": Platform.INSTAGRAM.value,
                "goal": "announcement",
                "include_hashtags": True,
                "brief": brief,
                "call_to_action": None,
                "prompt_version": PROMPT_VERSION,
            }
            system_prompt, user_prompt = build_caption_prompt(gen, _SAMPLE_KIT)
            req = CaptionRequest(
                model_id=entry.id,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                max_output_chars=max_output_chars_for_platform(spec),
            )
            parsed = await call_with_retry(
                lambda rem, a=adapter, k=key, r=req: _call_and_parse(a, k, r, rem),
                deadline_s=60.0,
            )
            fitted = fit_caption(parsed, spec, True)
            if not _is_mostly_latin(fitted.caption):
                live_report_collector.record(entry.id, "language:requested_override", "fail")
                pytest.fail(
                    f"{entry.id} did not follow English language override: {fitted.caption!r}"
                )
        live_report_collector.record(entry.id, "language:requested_override", "pass")

    if not any_ran:
        pytest.skip("No live provider contract keys configured in environment.")


async def _call_and_parse(
    adapter: object,
    key: SecretStr,
    req: CaptionRequest,
    timeout_s: float,
) -> ParsedCaption:
    from app.providers.base import ProviderAdapter

    assert isinstance(adapter, ProviderAdapter)
    res = await adapter.generate_caption(key, req, timeout_s=timeout_s)
    return parse_caption(res.text)
