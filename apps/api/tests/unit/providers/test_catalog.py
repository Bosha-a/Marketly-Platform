"""Unit tests for the version-controlled model catalog and ModelRegistry (T003, T004, T010)."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.main import create_app
from app.providers import catalog as catalog_mod
from app.providers.catalog import (
    ALLOWED_ASPECT_RATIOS,
    INITIAL_MODEL_IDS,
    RETIRED_MODEL_IDS,
    CatalogError,
    ModelEntry,
    ModelRegistry,
    clear_registry_cache,
    get_registry,
)
from app.schemas.credentials import Provider
from app.schemas.models import ModelKind


def _make_settings(*, fake_providers: bool = False) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="development",
        supabase_url="http://127.0.0.1:54321",  # type: ignore[arg-type]
        supabase_anon_key="anon-key",  # type: ignore[arg-type]
        supabase_service_role_key="service-role-key",  # type: ignore[arg-type]
        database_url="postgresql://postgres:postgres@127.0.0.1:54322/postgres",  # type: ignore[arg-type]
        cors_origins=["http://localhost:3000"],
        fake_providers=fake_providers,
        git_sha="catalog-test",
    )


def _initial_prod_toml(*, extra_block: str = "") -> str:
    return (
        """
[[models]]
id = "gemini-3.5-flash-lite"
provider = "gemini"
kind = "text"
display_name = "Gemini 3.5 Flash-Lite"
enabled = false

[[models]]
id = "gemini-nano-banana-2.1"
provider = "gemini"
kind = "image"
display_name = "Gemini Nano Banana 2.1"
aspect_ratios = ["1:1", "4:5", "1.91:1"]
enabled = false

[[models]]
id = "gpt-6.2-sol"
provider = "openai"
kind = "text"
display_name = "GPT-6.2 Sol"
enabled = false

[[models]]
id = "gpt-image-2.5-flare"
provider = "openai"
kind = "image"
display_name = "GPT Image 2.5 Flare"
aspect_ratios = ["1:1", "4:5", "1.91:1"]
enabled = false
""".strip()
        + ("\n\n" + extra_block.strip() if extra_block.strip() else "")
        + "\n"
    )


def _write_toml(tmp_path: Path, name: str, content: str) -> Path:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return path


def test_model_entry_is_frozen_and_forbids_extra_fields() -> None:
    entry = ModelEntry(
        id="gemini-3.5-flash-lite",
        provider=Provider.GEMINI,
        kind=ModelKind.TEXT,
        display_name="Gemini 3.5 Flash-Lite",
    )
    assert entry.enabled is False
    assert entry.aspect_ratios == ()
    assert entry.doc_url is None
    assert entry.verified_at is None

    with pytest.raises(ValidationError):
        entry.enabled = True

    with pytest.raises(ValidationError):
        ModelEntry(
            id="gemini-3.5-flash-lite",
            provider=Provider.GEMINI,
            kind=ModelKind.TEXT,
            display_name="Gemini 3.5 Flash-Lite",
            unexpected="boom",  # type: ignore[call-arg]
        )


@pytest.mark.parametrize(
    ("bad_id", "bad_display_name"),
    [
        ("", "Valid Name"),
        ("x" * 101, "Valid Name"),
        ("Gemini-Upper", "Valid Name"),
        ("-leading-dash", "Valid Name"),
        ("bad/slash", "Valid Name"),
        ("valid-id", ""),
        ("valid-id", "x" * 61),
    ],
)
def test_model_entry_field_constraints(bad_id: str, bad_display_name: str) -> None:
    with pytest.raises(ValidationError):
        ModelEntry(
            id=bad_id,
            provider=Provider.GEMINI,
            kind=ModelKind.TEXT,
            display_name=bad_display_name,
        )


def test_duplicate_model_id_rejected(tmp_path: Path) -> None:
    dup_block = """
[[models]]
id = "gpt-6.2-sol"
provider = "openai"
kind = "text"
display_name = "Duplicate GPT"
enabled = false
"""
    path = _write_toml(tmp_path, "dup.toml", _initial_prod_toml(extra_block=dup_block))
    with pytest.raises(CatalogError, match="gpt-6.2-sol"):
        ModelRegistry.load(path, fake=False)


@pytest.mark.parametrize("retired_id", sorted(RETIRED_MODEL_IDS))
def test_retired_model_id_rejected(tmp_path: Path, retired_id: str) -> None:
    provider = "openai" if retired_id.startswith("gpt-") else "gemini"
    kind = "image" if "image" in retired_id else "text"
    ratios = 'aspect_ratios = ["1:1"]\n' if kind == "image" else ""
    extra = f"""
[[models]]
id = "{retired_id}"
provider = "{provider}"
kind = "{kind}"
display_name = "Retired Model"
{ratios}enabled = false
"""
    path = _write_toml(tmp_path, "retired.toml", _initial_prod_toml(extra_block=extra))
    with pytest.raises(CatalogError, match=retired_id):
        ModelRegistry.load(path, fake=False)


def test_text_model_with_aspect_ratios_rejected(tmp_path: Path) -> None:
    extra = """
[[models]]
id = "fake-text-bad"
provider = "gemini"
kind = "text"
display_name = "Bad Text"
aspect_ratios = ["1:1"]
enabled = false
"""
    path = _write_toml(tmp_path, "text_ratios.toml", extra)
    with pytest.raises(CatalogError, match="fake-text-bad"):
        ModelRegistry.load(path, fake=True)


def test_image_model_without_aspect_ratios_rejected(tmp_path: Path) -> None:
    extra = """
[[models]]
id = "fake-image-empty"
provider = "openai"
kind = "image"
display_name = "Empty Image"
aspect_ratios = []
enabled = false
"""
    path = _write_toml(tmp_path, "img_empty.toml", extra)
    with pytest.raises(CatalogError, match="fake-image-empty"):
        ModelRegistry.load(path, fake=True)


def test_image_model_with_unknown_aspect_ratio_rejected(tmp_path: Path) -> None:
    extra = """
[[models]]
id = "fake-image-bad-ratio"
provider = "openai"
kind = "image"
display_name = "Bad Ratio"
aspect_ratios = ["16:9"]
enabled = false
"""
    path = _write_toml(tmp_path, "img_ratio.toml", extra)
    with pytest.raises(CatalogError, match="fake-image-bad-ratio"):
        ModelRegistry.load(path, fake=True)


def test_enabled_requires_doc_url_and_verified_at(tmp_path: Path) -> None:
    past = (date.today() - timedelta(days=1)).isoformat()
    future = (date.today() + timedelta(days=2)).isoformat()

    missing_doc = f"""
[[models]]
id = "fake-no-doc"
provider = "gemini"
kind = "text"
display_name = "No Doc"
verified_at = {past}
enabled = true
"""
    with pytest.raises(CatalogError, match="fake-no-doc"):
        ModelRegistry.load(_write_toml(tmp_path, "no_doc.toml", missing_doc), fake=True)

    http_doc = f"""
[[models]]
id = "fake-http-doc"
provider = "gemini"
kind = "text"
display_name = "HTTP Doc"
doc_url = "http://example.com/docs"
verified_at = {past}
enabled = true
"""
    with pytest.raises(CatalogError, match="fake-http-doc"):
        ModelRegistry.load(_write_toml(tmp_path, "http_doc.toml", http_doc), fake=True)

    missing_verified = """
[[models]]
id = "fake-no-date"
provider = "gemini"
kind = "text"
display_name = "No Date"
doc_url = "https://example.com/docs"
enabled = true
"""
    with pytest.raises(CatalogError, match="fake-no-date"):
        ModelRegistry.load(_write_toml(tmp_path, "no_date.toml", missing_verified), fake=True)

    future_verified = f"""
[[models]]
id = "fake-future-date"
provider = "gemini"
kind = "text"
display_name = "Future Date"
doc_url = "https://example.com/docs"
verified_at = {future}
enabled = true
"""
    with pytest.raises(CatalogError, match="fake-future-date"):
        ModelRegistry.load(_write_toml(tmp_path, "future_date.toml", future_verified), fake=True)


@pytest.fixture
def initial_launch_registry(tmp_path: Path) -> ModelRegistry:
    """The FR-008 launch state: the 4 initial models, none enabled yet."""
    # Leave out initial models retired since launch, so an owner-approved retirement
    # (adding the ID to RETIRED_MODEL_IDS) can't break this historical check.
    blocks = _initial_prod_toml().split("[[models]]")[1:]
    active = [b for b in blocks if not any(f'id = "{rid}"' in b for rid in RETIRED_MODEL_IDS)]
    toml = "".join(f"[[models]]{block}" for block in active)
    return ModelRegistry.load(_write_toml(tmp_path, "launch.toml", toml), fake=False)


def test_initial_launch_state_enables_nothing(initial_launch_registry: ModelRegistry) -> None:
    # FR-008: every initial model starts disabled until its live test passes. Checked on a
    # fixture, so enabling a verified model in models.toml doesn't break this test.
    assert {e.id for e in initial_launch_registry.all()} == INITIAL_MODEL_IDS - RETIRED_MODEL_IDS
    assert initial_launch_registry.enabled() == []
    assert all(entry.enabled is False for entry in initial_launch_registry.all())


def test_production_catalog_has_initial_models() -> None:
    clear_registry_cache()
    registry = get_registry(_make_settings(fake_providers=False))
    entries = {entry.id: entry for entry in registry.all()}

    assert (INITIAL_MODEL_IDS - RETIRED_MODEL_IDS).issubset(entries.keys())
    # Enabling is allowed, but only with evidence (FR-002); ModelEntry also enforces this.
    for entry in registry.enabled():
        assert entry.doc_url is not None and entry.doc_url.scheme == "https"
        assert entry.verified_at is not None

    expected = {
        "gemini-3.5-flash-lite": (Provider.GEMINI, ModelKind.TEXT, []),
        "gemini-nano-banana-2.1": (
            Provider.GEMINI,
            ModelKind.IMAGE,
            ["1:1", "4:5", "1.91:1"],
        ),
        "gpt-6.2-sol": (Provider.OPENAI, ModelKind.TEXT, []),
        "gpt-image-2.5-flare": (
            Provider.OPENAI,
            ModelKind.IMAGE,
            ["1:1", "4:5", "1.91:1"],
        ),
    }
    for model_id, (provider, kind, ratios) in expected.items():
        if model_id in RETIRED_MODEL_IDS:
            continue
        entry = entries[model_id]
        assert entry.provider == provider
        assert entry.kind == kind
        assert list(entry.aspect_ratios) == list(ratios)
        assert set(entry.aspect_ratios).issubset(ALLOWED_ASPECT_RATIOS)


def test_no_retired_models() -> None:
    clear_registry_cache()
    registry = get_registry(_make_settings(fake_providers=False))
    catalog_ids = {entry.id for entry in registry.all()}
    assert catalog_ids.isdisjoint(RETIRED_MODEL_IDS)
    assert {"gpt-image-1", "gemini-2.5-flash", "gemini-2.5-pro"}.issubset(RETIRED_MODEL_IDS)


def test_production_catalog_missing_initial_id_rejected(tmp_path: Path) -> None:
    incomplete = """
[[models]]
id = "gemini-3.5-flash-lite"
provider = "gemini"
kind = "text"
display_name = "Gemini 3.5 Flash-Lite"
enabled = false
"""
    path = _write_toml(tmp_path, "incomplete.toml", incomplete)
    with pytest.raises(CatalogError, match="missing initial"):
        ModelRegistry.load(path, fake=False)


def test_retired_initial_model_may_be_removed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Retirement runbook: remove the row and add the ID to RETIRED_MODEL_IDS. The catalog
    # must still load; other missing initial models are still refused.
    monkeypatch.setattr(
        catalog_mod, "RETIRED_MODEL_IDS", RETIRED_MODEL_IDS | {"gpt-image-2.5-flare"}
    )
    without_flare = _initial_prod_toml().split('[[models]]\nid = "gpt-image-2.5-flare"')[0]
    registry = ModelRegistry.load(_write_toml(tmp_path, "retired.toml", without_flare), fake=False)
    assert registry.get("gpt-image-2.5-flare") is None

    without_sol = without_flare.split('[[models]]\nid = "gpt-6.2-sol"')[0]
    with pytest.raises(CatalogError, match="gpt-6.2-sol"):
        ModelRegistry.load(_write_toml(tmp_path, "missing.toml", without_sol), fake=False)


def test_fake_catalog_accepts_only_fake_prefix_ids(tmp_path: Path) -> None:
    non_fake = """
[[models]]
id = "gpt-6.2-sol"
provider = "openai"
kind = "text"
display_name = "Not Fake"
doc_url = "https://example.com/docs"
verified_at = 2026-12-01
enabled = true
"""
    path = _write_toml(tmp_path, "non_fake.toml", non_fake)
    with pytest.raises(CatalogError, match="gpt-6.2-sol"):
        ModelRegistry.load(path, fake=True)


def test_fake_catalog_only_with_fake_providers() -> None:
    clear_registry_cache()
    prod_registry = get_registry(_make_settings(fake_providers=False))
    fake_registry = get_registry(_make_settings(fake_providers=True))

    prod_ids = {e.id for e in prod_registry.all()}
    fake_ids = {e.id for e in fake_registry.all()}

    assert all(not model_id.startswith("fake-") for model_id in prod_ids)
    assert fake_ids == {
        "fake-text-gemini",
        "fake-image-gemini",
        "fake-text-openai",
        "fake-image-openai",
    }
    assert len(fake_registry.enabled()) == 4
    assert prod_registry.get("fake-text-gemini") is None
    assert fake_registry.get("gpt-6.2-sol") is None


def test_create_app_fails_on_broken_catalog_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    clear_registry_cache()
    monkeypatch.setattr(catalog_mod, "CATALOG_DIR", tmp_path)
    try:
        with pytest.raises(CatalogError):
            create_app(_make_settings(fake_providers=False))
    finally:
        clear_registry_cache()


def _entry(**overrides: object) -> ModelEntry:
    base: dict[str, object] = {
        "id": "some-image-model",
        "provider": Provider.OPENAI,
        "kind": ModelKind.IMAGE,
        "display_name": "Some Image",
        "aspect_ratios": ("1:1",),
    }
    base.update(overrides)
    return ModelEntry.model_validate(base)


@pytest.mark.parametrize("step", [1, 16, 64])
def test_size_step_accepted_on_image_models(step: int) -> None:
    assert _entry(size_step=step).size_step == step


def test_size_step_defaults_to_none() -> None:
    assert _entry().size_step is None


@pytest.mark.parametrize("step", [0, 65, -16])
def test_size_step_out_of_range_rejected(step: int) -> None:
    with pytest.raises(ValidationError):
        _entry(size_step=step)


def test_size_step_rejected_on_text_models() -> None:
    with pytest.raises(ValidationError):
        _entry(kind=ModelKind.TEXT, aspect_ratios=(), size_step=16)


@pytest.mark.parametrize("fake", [False, True])
def test_catalog_size_steps_only_on_openai_image_models(fake: bool) -> None:
    path = catalog_mod.CATALOG_DIR / ("models.fake.toml" if fake else "models.toml")
    registry = ModelRegistry.load(path, fake=fake)
    steps = {entry.id: entry.size_step for entry in registry.all() if entry.size_step}
    expected_id = "fake-image-openai" if fake else "gpt-image-2.5-flare"
    assert steps == {expected_id: 16}
