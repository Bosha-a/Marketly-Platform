"""Parse the final verdict line of an AI code review comment."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Literal

EXACT_PASS_LINE = "AI-REVIEW-VERDICT: pass"


def parse_verdict(comment_text: str) -> Literal["pass", "fail"]:
    """Return 'pass' only if the final non-empty line is `AI-REVIEW-VERDICT: pass`."""
    lines = [line.strip() for line in comment_text.splitlines() if line.strip()]
    if not lines:
        return "fail"
    return "pass" if lines[-1] == EXACT_PASS_LINE else "fail"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Parse AI review verdict line.")
    parser.add_argument("--file", type=Path, help="Read review text from file instead of stdin.")
    parser.add_argument(
        "--exit-code",
        action="store_true",
        help="Exit with code 1 when verdict is fail.",
    )
    args = parser.parse_args(argv)

    if args.file:
        text = args.file.read_text(encoding="utf-8")
    else:
        text = sys.stdin.read()
    verdict = parse_verdict(text)
    print(verdict)
    if args.exit_code and verdict != "pass":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
