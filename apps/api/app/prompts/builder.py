"""Pure prompt construction and delimiter escaping for post generation (FR-004, FR-006, FR-007)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.domain.platforms import PLATFORMS, AspectRatio, PlatformSpec
from app.prompts import PROMPT_VERSION, load_template
from app.schemas.brand_kits import Platform

_PLATFORM_LABELS: dict[Platform, str] = {
    Platform.FACEBOOK: "Facebook",
    Platform.INSTAGRAM: "Instagram",
    Platform.LINKEDIN: "LinkedIn",
}


def escape(text: str) -> str:
    """Escape XML-like delimiter characters in user-supplied text."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _field(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def max_output_chars_for_platform(spec: PlatformSpec) -> int:
    """Compute CaptionRequest.max_output_chars (<= 5,000) for a platform."""
    return min(min(spec.caption_hard_limit, 5000) + 500, 5000)


def _format_colors(kit_snapshot: Mapping[str, Any]) -> str:
    colors = kit_snapshot.get("colors") or []
    parts: list[str] = []
    for entry in colors:
        hex_val = str(entry.get("hex", ""))
        role = str(entry.get("role", ""))
        parts.append(f"{hex_val} ({role})")
    return ", ".join(parts) if parts else "none specified"


def _format_fonts(kit_snapshot: Mapping[str, Any]) -> str:
    fonts = kit_snapshot.get("fonts") or {}
    heading = fonts.get("heading") or {}
    body = fonts.get("body") or {}
    h_fam = escape(str(heading.get("family", "")))
    h_fb = str(heading.get("fallback", ""))
    b_fam = escape(str(body.get("family", "")))
    b_fb = str(body.get("fallback", ""))
    return f"heading {h_fam} ({h_fb}), body {b_fam} ({b_fb})"


def _hashtag_rule(spec: PlatformSpec, include_hashtags: bool) -> str:
    if not include_hashtags:
        return "no hashtags"
    if spec.hashtags_min > 0:
        return f"{spec.hashtags_min}–{spec.hashtags_max} hashtags"
    return f"at most {spec.hashtags_max} hashtags"


def build_caption_prompt(
    gen: Any,
    kit_snapshot: Mapping[str, Any],
    *,
    version: str = PROMPT_VERSION,
) -> tuple[str, str]:
    """Build ``(system_prompt, user_prompt)`` keeping user text isolated in delimiters."""
    platform = Platform(str(_field(gen, "platform")))
    spec = PLATFORMS[platform]
    goal = str(_field(gen, "goal"))
    include_hashtags = bool(_field(gen, "include_hashtags"))
    brief = str(_field(gen, "brief"))
    call_to_action = _field(gen, "call_to_action")

    target_min, target_max = spec.caption_target
    template = load_template(platform.value, version)
    system_prompt = template.format(
        platform_name=_PLATFORM_LABELS[platform],
        goal=goal,
        caption_target=f"{target_min}–{target_max} characters",
        hashtag_rule=_hashtag_rule(spec, include_hashtags),
        kit_name=escape(str(kit_snapshot.get("name", ""))),
        kit_colors=_format_colors(kit_snapshot),
        kit_fonts=_format_fonts(kit_snapshot),
    )

    user_lines = [f"<user_brief>{escape(brief)}</user_brief>"]
    if call_to_action is not None and str(call_to_action) != "":
        user_lines.append(f"<call_to_action>{escape(str(call_to_action))}</call_to_action>")
    user_prompt = "\n".join(user_lines)
    return system_prompt, user_prompt


def build_image_prompt(
    gen: Any,
    kit_snapshot: Mapping[str, Any],
    aspect_ratio: AspectRatio,
) -> str:
    """Build a visual prompt containing platform, goal, escaped brief, colors, and ratio."""
    platform = Platform(str(_field(gen, "platform")))
    goal = str(_field(gen, "goal"))
    brief = escape(str(_field(gen, "brief")))
    colors_text = _format_colors(kit_snapshot)
    return (
        f"Social media post visual for {_PLATFORM_LABELS[platform]} "
        f"(goal: {goal}). "
        f'Scene description: "{brief}". '
        f"Brand colors: {colors_text}. "
        f"Aspect ratio: {aspect_ratio}."
    )
