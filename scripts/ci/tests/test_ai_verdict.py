from __future__ import annotations

from pathlib import Path

import pytest
from ai_verdict import main, parse_verdict


def test_accepts_exact_final_pass_line() -> None:
    comment = "## AI Review\n\nLooks clean.\n\nAI-REVIEW-VERDICT: pass\n"
    assert parse_verdict(comment) == "pass"


def test_rejects_missing_or_malformed_verdict() -> None:
    assert parse_verdict("Looks clean.") == "fail"
    assert parse_verdict("") == "fail"
    assert parse_verdict("AI-REVIEW-VERDICT: fail") == "fail"


@pytest.mark.parametrize(
    "comment",
    [
        "AI-REVIEW-VERDICT: pass\nTrailing note",
        "AI-REVIEW-VERDICT: pass!",
        "AI-REVIEW-VERDICT: PASS",
        "Verdict: AI-REVIEW-VERDICT: pass",
        "AI-REVIEW-VERDICT: maybe",
    ],
)
def test_treats_non_exact_or_non_final_verdict_as_fail(comment: str) -> None:
    assert parse_verdict(comment) == "fail"


def test_cli_reads_the_verdict_from_a_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    review = tmp_path / "review.md"
    review.write_text("OK\nAI-REVIEW-VERDICT: pass", encoding="utf-8")
    assert main(["--file", str(review), "--exit-code"]) == 0
    assert capsys.readouterr().out.strip() == "pass"
    review.write_text("Problem\nAI-REVIEW-VERDICT: fail", encoding="utf-8")
    assert main(["--file", str(review), "--exit-code"]) == 1
