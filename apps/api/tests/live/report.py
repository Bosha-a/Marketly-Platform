"""Live provider contract report, CI summary/gate, and stdlib image header checks (T028).

Run as a module from ``apps/api`` to summarise a report in CI::

    python -m tests.live.report live-report.json --summary "$GITHUB_STEP_SUMMARY" --gate
"""

from __future__ import annotations

import argparse
import json
import os
import struct
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.providers.catalog import ModelEntry
from app.providers.gemini import _ASPECT_RATIO_MAP as _GEMINI_RATIOS
from app.providers.openai import _IMAGE_SIZE_MAP as _OPENAI_SIZES
from app.schemas.credentials import Provider
from app.schemas.models import ModelKind

_BASE_RATIOS: dict[str, float] = {
    "1:1": 1.0,
    "4:5": 4.0 / 5.0,
    "1.91:1": 1.91,
}


def _ratio_of(spec: str, sep: str) -> float:
    left, right = spec.split(sep)
    return float(left) / float(right)


# The ratio each adapter actually requests for a catalog ratio. Providers that can't produce
# the exact ratio are asked for the nearest supported one, and feature 011 center-crops the
# result (its FR-002). Derived from the adapters' own maps so the two can never drift apart.
NEAREST_SUPPORTED_RATIOS: dict[tuple[Provider, str], float] = {
    **{(Provider.GEMINI, k): _ratio_of(v, ":") for k, v in _GEMINI_RATIOS.items()},
    **{(Provider.OPENAI, k): _ratio_of(v, "x") for k, v in _OPENAI_SIZES.items()},
}

_RATIO_TOLERANCE = 0.02

_JPEG_STANDALONE_MARKERS = frozenset(
    {0x00, 0x01, 0xD0, 0xD1, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0xD8, 0xD9}
)
_JPEG_SOF_MARKERS = frozenset(
    {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
)


@dataclass(frozen=True, slots=True)
class LiveModelReport:
    """Recorded live check outcomes for one catalog model."""

    id: str
    provider: Provider
    kind: ModelKind
    checks: dict[str, str]
    enabled: bool = False
    required_checks: tuple[str, ...] = ()

    def is_eligible(self) -> bool:
        """Return True only when every required check ran and every recorded check passed.

        A check that never recorded a result (for example, the session stopped mid-model)
        makes the model ineligible, so the report never attests a partial run (PRV-AC4).
        """
        if not self.checks or any(name not in self.checks for name in self.required_checks):
            return False
        return all(status == "pass" for status in self.checks.values())

    def to_dict(self) -> dict[str, Any]:
        """Serialize into the contracts/live-suite.md JSON shape."""
        return {
            "id": self.id,
            "provider": self.provider.value,
            "kind": self.kind.value,
            "enabled": self.enabled,
            "checks": dict(self.checks),
            "eligible": self.is_eligible(),
        }


def build_live_report(
    *,
    commit: str,
    models: Sequence[LiveModelReport],
    run_at: datetime | None = None,
) -> dict[str, Any]:
    """Build the top-level ``live-report.json`` dictionary."""
    timestamp = (run_at if run_at is not None else datetime.now(UTC)).astimezone(UTC)
    return {
        "run_at": timestamp.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "commit": commit,
        "models": [model.to_dict() for model in models],
    }


def required_checks(entry: ModelEntry) -> tuple[str, ...]:
    """Every check a catalog entry must pass to be eligible (contracts/live-suite.md)."""
    if entry.kind == ModelKind.TEXT:
        return ("verify", "caption")
    return ("verify", *(f"image:{ratio}" for ratio in entry.aspect_ratios))


def resolve_commit_sha() -> str:
    """Return ``GITHUB_SHA`` in CI, the local short HEAD otherwise, or ``unknown``."""
    env_sha = os.environ.get("GITHUB_SHA", "").strip()
    if env_sha:
        return env_sha
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return proc.stdout.strip() if proc.returncode == 0 and proc.stdout.strip() else "unknown"


class LiveReportCollector:
    """Collect per-model check results across a live test session."""

    def __init__(self, entries: Sequence[ModelEntry]) -> None:
        self._entries = {entry.id: entry for entry in entries}
        self._checks: dict[str, dict[str, str]] = {entry.id: {} for entry in entries}

    def record(self, model_id: str, check_name: str, status: str) -> None:
        """Record one check outcome (``pass``, ``skipped`` or ``fail:<reason>``)."""
        self._checks.setdefault(model_id, {})[check_name] = status

    def build_payload(self, *, commit: str | None = None) -> dict[str, Any]:
        """Build the report for every catalog entry, including ones never checked."""
        models = [
            LiveModelReport(
                id=entry.id,
                provider=entry.provider,
                kind=entry.kind,
                checks=self._checks.get(entry.id, {}),
                enabled=entry.enabled,
                required_checks=required_checks(entry),
            )
            for entry in self._entries.values()
        ]
        return build_live_report(
            commit=commit if commit is not None else resolve_commit_sha(), models=models
        )


def enabled_not_eligible(payload: dict[str, Any]) -> list[str]:
    """Return IDs of enabled models that are not eligible (failed, skipped or unchecked)."""
    return [
        str(model["id"])
        for model in payload.get("models", [])
        if model.get("enabled") and not model.get("eligible")
    ]


def _md_cell(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def render_summary(payload: dict[str, Any] | None) -> str:
    """Render the report as a Markdown job summary."""
    lines = ["## Live Provider Contract Report", ""]
    if payload is None:
        lines.append("Report file `live-report.json` was not produced.")
        return "\n".join(lines) + "\n"
    lines += [
        f"- **Run at**: `{payload.get('run_at', 'unknown')}`",
        f"- **Commit**: `{payload.get('commit', 'unknown')}`",
        "",
        "| Model | Provider | Kind | Enabled | Eligible | Checks |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for model in payload.get("models", []):
        checks = ", ".join(
            f"`{_md_cell(k)}={_md_cell(v)}`" for k, v in model.get("checks", {}).items()
        )
        lines.append(
            f"| `{_md_cell(model.get('id'))}` | {_md_cell(model.get('provider'))} "
            f"| {_md_cell(model.get('kind'))} | {'yes' if model.get('enabled') else 'no'} "
            f"| {'yes' if model.get('eligible') else 'no'} | {checks or '—'} |"
        )
    blocking = enabled_not_eligible(payload)
    if blocking:
        lines += ["", f"**Release gate: FAILED.** Enabled but not eligible: {', '.join(blocking)}"]
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    """Write a job summary for a report and optionally gate on enabled models."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--summary", type=Path, default=None)
    parser.add_argument(
        "--gate", action="store_true", help="fail if an enabled model is not eligible"
    )
    args = parser.parse_args(argv)

    payload: dict[str, Any] | None = None
    if args.report.exists():
        payload = json.loads(args.report.read_text(encoding="utf-8"))
    if args.summary is not None:
        with args.summary.open("a", encoding="utf-8") as handle:
            handle.write(render_summary(payload))
    if not args.gate:
        return 0
    if payload is None:
        print(f"Live report {args.report} is missing.", file=sys.stderr)
        return 1
    blocking = enabled_not_eligible(payload)
    if blocking:
        print(f"Enabled models not eligible: {', '.join(blocking)}", file=sys.stderr)
        return 1
    return 0


def _png_dimensions(data: bytes) -> tuple[int, int]:
    if len(data) < 24 or data[12:16] != b"IHDR":
        raise ValueError("Invalid PNG header")
    width, height = struct.unpack(">II", data[16:24])
    if width <= 0 or height <= 0:
        raise ValueError("Invalid PNG dimensions")
    return width, height


def _jpeg_dimensions(data: bytes) -> tuple[int, int]:
    pos = 2
    length = len(data)
    while pos < length:
        if data[pos] != 0xFF:
            pos += 1
            continue
        while pos < length and data[pos] == 0xFF:
            pos += 1
        if pos >= length:
            break
        marker = data[pos]
        pos += 1
        if marker in _JPEG_STANDALONE_MARKERS:
            if marker == 0xD9:
                break
            continue
        if pos + 2 > length:
            raise ValueError("Truncated JPEG segment length")
        seg_len = struct.unpack(">H", data[pos : pos + 2])[0]
        if seg_len < 2 or pos + seg_len > length:
            raise ValueError("Invalid JPEG segment length")
        if marker in _JPEG_SOF_MARKERS:
            if seg_len < 7:
                raise ValueError("Truncated JPEG SOF segment")
            height, width = struct.unpack(">HH", data[pos + 3 : pos + 7])
            if width <= 0 or height <= 0:
                raise ValueError("Invalid JPEG dimensions")
            return width, height
        pos += seg_len
    raise ValueError("JPEG SOF marker not found")


def _webp_dimensions(data: bytes) -> tuple[int, int]:
    if len(data) < 20:
        raise ValueError("Truncated WebP header")
    chunk = data[12:16]
    if chunk == b"VP8 ":
        if len(data) < 30:
            raise ValueError("Truncated VP8 header")
        if data[23:26] != b"\x9d\x01\x2a":
            raise ValueError("Invalid VP8 start code")
        w_raw, h_raw = struct.unpack("<HH", data[26:30])
        width, height = w_raw & 0x3FFF, h_raw & 0x3FFF
    elif chunk == b"VP8L":
        if len(data) < 25:
            raise ValueError("Truncated VP8L header")
        if data[20] != 0x2F:
            raise ValueError("Invalid VP8L signature")
        bits = struct.unpack("<I", data[21:25])[0]
        width = (bits & 0x3FFF) + 1
        height = ((bits >> 14) & 0x3FFF) + 1
    elif chunk == b"VP8X":
        if len(data) < 30:
            raise ValueError("Truncated VP8X header")
        width = int.from_bytes(data[24:27], "little") + 1
        height = int.from_bytes(data[27:30], "little") + 1
    else:
        raise ValueError(f"Unsupported WebP chunk: {chunk!r}")

    if width <= 0 or height <= 0:
        raise ValueError("Invalid WebP dimensions")
    return width, height


def image_dimensions(data: bytes) -> tuple[int, int]:
    """Read ``(width, height)`` from PNG, JPEG, or WebP headers using stdlib only."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return _png_dimensions(data)
    if data.startswith(b"\xff\xd8"):
        return _jpeg_dimensions(data)
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return _webp_dimensions(data)
    raise ValueError("Unsupported or unrecognized image format")


def ratio_ok(requested: str, actual: float, provider: Provider) -> bool:
    """Return True when ``actual`` is within 2% of ``requested`` or of the ratio the
    provider's adapter actually requests for it (``NEAREST_SUPPORTED_RATIOS``)."""
    if requested not in _BASE_RATIOS or actual <= 0:
        return False
    targets = [_BASE_RATIOS[requested]]
    nearest = NEAREST_SUPPORTED_RATIOS.get((provider, requested))
    if nearest is not None:
        targets.append(nearest)
    return any(abs(actual - target) / target <= _RATIO_TOLERANCE for target in targets)


if __name__ == "__main__":
    raise SystemExit(main())
