"""Unit tests for the live provider report builder and image header helpers (T026)."""

from __future__ import annotations

import json
import struct
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.providers.catalog import ALLOWED_ASPECT_RATIOS, ModelEntry
from app.schemas.credentials import Provider
from app.schemas.models import ModelKind
from tests.live.report import (
    NEAREST_SUPPORTED_RATIOS,
    LiveModelReport,
    LiveReportCollector,
    build_live_report,
    enabled_not_eligible,
    image_dimensions,
    main,
    ratio_ok,
    render_summary,
)


def _make_png(width: int, height: int) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr + b"\x00\x00\x00\x00"


def _make_jpeg(width: int, height: int) -> bytes:
    # Minimal SOI + APP0 + SOF0 segment + EOI
    app0 = b"\xff\xe0" + struct.pack(">H", 6) + b"JFIF"
    sof0_body = struct.pack(">BHHB", 8, height, width, 3) + (b"\x01\x11\x00" * 3)
    sof0 = b"\xff\xc0" + struct.pack(">H", len(sof0_body) + 2) + sof0_body
    return b"\xff\xd8" + app0 + sof0 + b"\xff\xd9"


def _make_webp_vp8(width: int, height: int) -> bytes:
    payload = b"\x00\x00\x00" + b"\x9d\x01\x2a" + struct.pack("<HH", width, height)
    chunk = b"VP8 " + struct.pack("<I", len(payload)) + payload
    return b"RIFF" + struct.pack("<I", 4 + len(chunk)) + b"WEBP" + chunk


def _make_webp_vp8l(width: int, height: int) -> bytes:
    bits = (width - 1) | ((height - 1) << 14)
    payload = b"\x2f" + struct.pack("<I", bits)
    chunk = b"VP8L" + struct.pack("<I", len(payload)) + payload
    return b"RIFF" + struct.pack("<I", 4 + len(chunk)) + b"WEBP" + chunk


def _make_webp_vp8x(width: int, height: int) -> bytes:
    w_bytes = (width - 1).to_bytes(3, "little")
    h_bytes = (height - 1).to_bytes(3, "little")
    payload = b"\x00\x00\x00\x00" + w_bytes + h_bytes
    chunk = b"VP8X" + struct.pack("<I", len(payload)) + payload
    return b"RIFF" + struct.pack("<I", 4 + len(chunk)) + b"WEBP" + chunk


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (_make_png(1024, 1024), (1024, 1024)),
        (_make_jpeg(1080, 1350), (1080, 1350)),
        (_make_webp_vp8(1200, 627), (1200, 627)),
        (_make_webp_vp8l(1024, 1536), (1024, 1536)),
        (_make_webp_vp8x(1536, 1024), (1536, 1024)),
    ],
)
def test_image_dimensions_reads_png_jpeg_webp_headers(
    data: bytes, expected: tuple[int, int]
) -> None:
    assert image_dimensions(data) == expected


def test_image_dimensions_rejects_invalid_bytes() -> None:
    with pytest.raises(ValueError):
        image_dimensions(b"not an image")


def test_ratio_ok_applies_two_percent_tolerance_and_nearest_191_rule() -> None:
    assert ratio_ok("1:1", 1.0, Provider.GEMINI) is True
    assert ratio_ok("1:1", 1.019, Provider.OPENAI) is True
    assert ratio_ok("1:1", 1.025, Provider.OPENAI) is False

    assert ratio_ok("4:5", 0.8, Provider.GEMINI) is True
    assert ratio_ok("4:5", 0.785, Provider.GEMINI) is True
    assert ratio_ok("4:5", 0.75, Provider.GEMINI) is False

    # 1.91:1 accepts exact 1.91 or provider nearest-supported (16:9 Gemini, 3:2 OpenAI).
    assert ratio_ok("1.91:1", 1.91, Provider.GEMINI) is True
    assert ratio_ok("1.91:1", 16 / 9, Provider.GEMINI) is True
    assert ratio_ok("1.91:1", 1.5, Provider.GEMINI) is False

    assert ratio_ok("1.91:1", 1.91, Provider.OPENAI) is True
    assert ratio_ok("1.91:1", 1536 / 1024, Provider.OPENAI) is True
    assert ratio_ok("1.91:1", 16 / 9, Provider.OPENAI) is False

    # OpenAI has no 4:5 size: its adapter requests 1024x1536 (2:3), which feature 011 crops.
    assert ratio_ok("4:5", 1024 / 1536, Provider.OPENAI) is True
    # Gemini supports 4:5 natively, so 2:3 is a real failure there.
    assert ratio_ok("4:5", 1024 / 1536, Provider.GEMINI) is False


def test_nearest_ratios_cover_every_catalog_ratio_for_every_provider() -> None:
    for provider in Provider:
        for ratio in ALLOWED_ASPECT_RATIOS:
            assert (provider, ratio) in NEAREST_SUPPORTED_RATIOS, (provider, ratio)


def test_live_report_eligibility_and_skipped_never_pass() -> None:
    run_at = datetime(2026, 12, 13, 3, 0, 0, tzinfo=UTC)
    report = build_live_report(
        commit="abc1234",
        run_at=run_at,
        models=[
            LiveModelReport(
                id="gpt-6.2-sol",
                provider=Provider.OPENAI,
                kind=ModelKind.TEXT,
                checks={"verify": "pass", "caption": "pass"},
            ),
            LiveModelReport(
                id="gemini-nano-banana-2.1",
                provider=Provider.GEMINI,
                kind=ModelKind.IMAGE,
                checks={
                    "verify": "pass",
                    "image:1:1": "pass",
                    "image:4:5": "pass",
                    "image:1.91:1": "fail:ratio 1.78 vs 1.91",
                },
            ),
            LiveModelReport(
                id="gemini-3.5-flash-lite",
                provider=Provider.GEMINI,
                kind=ModelKind.TEXT,
                checks={"verify": "skipped", "caption": "skipped"},
            ),
        ],
    )

    assert report["run_at"] == "2026-12-13T03:00:00Z"
    assert report["commit"] == "abc1234"
    models = report["models"]
    assert isinstance(models, list)
    assert len(models) == 3

    assert models[0]["eligible"] is True
    assert models[1]["eligible"] is False
    assert models[2]["eligible"] is False
    assert models[2]["checks"] == {"verify": "skipped", "caption": "skipped"}
    assert all(model["enabled"] is False for model in models)


def _entry(model_id: str, *, enabled: bool) -> ModelEntry:
    extra: dict[str, object] = (
        {"doc_url": "https://example.com/docs", "verified_at": "2026-12-01"} if enabled else {}
    )
    return ModelEntry.model_validate(
        {
            "id": model_id,
            "provider": "openai",
            "kind": "text",
            "display_name": model_id,
            "enabled": enabled,
            **extra,
        }
    )


def test_collector_reports_unchecked_models_and_enabled_flag() -> None:
    collector = LiveReportCollector(
        [_entry("on-ok", enabled=True), _entry("on-unrun", enabled=True)]
    )
    collector.record("on-ok", "verify", "pass")
    collector.record("on-ok", "caption", "pass")

    payload = collector.build_payload(commit="abc")
    by_id = {m["id"]: m for m in payload["models"]}
    assert by_id["on-ok"] == {
        "id": "on-ok",
        "provider": "openai",
        "kind": "text",
        "enabled": True,
        "checks": {"verify": "pass", "caption": "pass"},
        "eligible": True,
    }
    # A model with no recorded checks is never eligible.
    assert by_id["on-unrun"]["eligible"] is False
    assert enabled_not_eligible(payload) == ["on-unrun"]


def test_gate_fails_only_for_enabled_models_that_are_not_eligible(tmp_path: Path) -> None:
    payload = {
        "run_at": "2026-12-13T03:00:00Z",
        "commit": "abc",
        "models": [
            {"id": "candidate", "enabled": False, "eligible": False, "checks": {}},
            {"id": "live", "enabled": True, "eligible": True, "checks": {"verify": "pass"}},
        ],
    }
    report = tmp_path / "live-report.json"
    report.write_text(json.dumps(payload), encoding="utf-8")
    summary = tmp_path / "summary.md"

    assert main([str(report), "--summary", str(summary), "--gate"]) == 0
    assert "| `candidate` |" in summary.read_text(encoding="utf-8")

    payload["models"][1]["eligible"] = False  # type: ignore[index]
    report.write_text(json.dumps(payload), encoding="utf-8")
    assert main([str(report), "--gate"]) == 1
    assert "Release gate: FAILED" in render_summary(payload)


def test_gate_fails_when_report_is_missing(tmp_path: Path) -> None:
    summary = tmp_path / "summary.md"
    assert main([str(tmp_path / "absent.json"), "--summary", str(summary), "--gate"]) == 1
    assert "was not produced" in summary.read_text(encoding="utf-8")


def test_summary_escapes_table_pipes() -> None:
    payload = {"models": [{"id": "m", "checks": {"verify": "fail:a|b"}}]}
    assert "fail:a\\|b" in render_summary(payload)


def test_partial_run_is_never_eligible() -> None:
    image = ModelEntry.model_validate(
        {
            "id": "img",
            "provider": "openai",
            "kind": "image",
            "display_name": "img",
            "aspect_ratios": ["1:1", "4:5"],
        }
    )
    collector = LiveReportCollector([image])
    # The session stopped after verify and one ratio: the 4:5 check never recorded a result.
    collector.record("img", "verify", "pass")
    collector.record("img", "image:1:1", "pass")
    payload = collector.build_payload(commit="abc")
    assert payload["models"][0]["eligible"] is False

    collector.record("img", "image:4:5", "pass")
    assert collector.build_payload(commit="abc")["models"][0]["eligible"] is True
