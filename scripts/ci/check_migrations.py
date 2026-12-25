"""Enforce forward-only, test-backed, least-privilege rules on SQL migrations."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

MIGRATION_NAME_RE = re.compile(r"^(\d{14})_[a-z0-9_]+\.sql$")
# One-time exceptions to immutable history: path -> the only git blob id it may change to.
# These two lock tables but had no transaction, so a new database could not be set up, and no
# later migration could repair that. Only `begin;` and `commit;` were added.
APPROVED_REWRITES: dict[str, str] = {
    "supabase/migrations/20261212003000_brand_assets_api_only_writes.sql": (
        "a816b8356521b119bcc97be8142eee7845ee0927"
    ),
    "supabase/migrations/20261212006000_generation_safeguards.sql": (
        "23b45506af0955510ab3bbf4a0ae374d8b5022a2"
    ),
}

CONTRACT_COMMENT_RE = re.compile(r"^--\s*contract:\s*(.+)$", re.IGNORECASE)

DESTRUCTIVE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bdrop\s+table\b", re.IGNORECASE), "DROP TABLE"),
    (
        # COLUMN is optional in PostgreSQL (`alter table t drop x`). Non-destructive drops
        # (constraint, default, not null, identity, expression) are excluded.
        re.compile(
            r"\balter\s+table\b[^;]*?\bdrop\s+(?:column\s+)?(?:if\s+exists\s+)?"
            r"(?!constraint\b|default\b|not\s+null\b|identity\b|expression\b)[\w\"]+",
            re.IGNORECASE,
        ),
        "DROP COLUMN",
    ),
    (
        # COLUMN is optional here too (`alter table t alter x type int`).
        re.compile(
            r"\balter\s+(?:column\s+)?(?:\"[^\"]+\"|[a-zA-Z_][a-zA-Z0-9_]*)\s+(?:set\s+data\s+)?type\b",
            re.IGNORECASE,
        ),
        "ALTER COLUMN ... TYPE",
    ),
    (
        # Any rename inside an ALTER, including a column rename without the COLUMN
        # keyword (`alter table t rename old to new`).
        re.compile(
            r"\balter\s+(?:table|type|view|materialized\s+view|index|schema|function)\b"
            r"[^;]*?\brename\b",
            re.IGNORECASE,
        ),
        "RENAME",
    ),
    (
        re.compile(
            r"(?:^|;)\s*truncate\b|\btruncate\s+(?:table|only)\b",
            re.IGNORECASE,
        ),
        "TRUNCATE",
    ),
)

# A name without a schema (`create table foo`) lands in public via the search path.
_UNQUALIFIED_NAME = r"(?![\w\"]+\s*\.)[\w\"]+"

SCHEMA_OR_POLICY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\bcreate\s+(?:unlogged\s+)?table\s+(?:if\s+not\s+exists\s+)?" + _UNQUALIFIED_NAME,
        re.IGNORECASE,
    ),
    re.compile(
        r"\balter\s+table\s+(?:if\s+exists\s+)?(?:only\s+)?" + _UNQUALIFIED_NAME,
        re.IGNORECASE,
    ),
    re.compile(
        r"\bcreate\s+table\s+(?:if\s+not\s+exists\s+)?(?:public|storage)\.",
        re.IGNORECASE,
    ),
    re.compile(
        r"\balter\s+table\s+(?:only\s+)?(?:public|storage)\.",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:create|alter)\s+policy\b[^;]*?\bon\s+(?:(?:public|storage)\.|"
        + _UNQUALIFIED_NAME
        + r")",
        re.IGNORECASE,
    ),
)

BYPASS_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"\bbypassrls\b", re.IGNORECASE),
        "BYPASSRLS is forbidden in migrations",
    ),
    (
        re.compile(
            r"\b(?:create|alter)\s+policy\b[^;]*?\bto\s+(?:[^;]*?,\s*)?anon\b",
            re.IGNORECASE,
        ),
        "policies targeting anon are forbidden",
    ),
    (
        re.compile(
            r"\b(?:using|with\s+check)\s*\(\s*true\s*\)",
            re.IGNORECASE,
        ),
        "unconditional (true) RLS policy predicate is forbidden",
    ),
    (
        re.compile(
            r"\bgrant\b[^;]*?\bto\s+(?:[^;]*?,\s*)?anon\b",
            re.IGNORECASE,
        ),
        "granting privileges to anon is forbidden",
    ),
    (
        # PUBLIC includes anon, so a grant to public is a grant to anon.
        re.compile(
            r"\bgrant\b[^;]*?\bto\s+(?:[^;]*?,\s*)?public\b",
            re.IGNORECASE,
        ),
        "granting privileges to public (which includes anon) is forbidden",
    ),
    (
        re.compile(r"\bdisable\s+row\s+level\s+security\b", re.IGNORECASE),
        "disabling row level security is forbidden",
    ),
)


def _run_git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "core.quotepath=false", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


def _strip_sql_comments(sql: str) -> tuple[str, bool]:
    """Strip SQL `--` and `/* ... */` comments while preserving line numbers.

    Returns the stripped SQL and whether any valid `-- contract: <reason>` marker exists.
    """
    out: list[str] = []
    has_contract = False
    n = len(sql)
    i = 0
    in_single_quote = False
    block_depth = 0

    while i < n:
        ch = sql[i]

        if block_depth > 0:
            if ch == "/" and i + 1 < n and sql[i + 1] == "*":
                block_depth += 1
                out.extend((" ", " "))
                i += 2
            elif ch == "*" and i + 1 < n and sql[i + 1] == "/":
                block_depth -= 1
                out.extend((" ", " "))
                i += 2
            elif ch == "\n":
                out.append("\n")
                i += 1
            else:
                out.append(" ")
                i += 1
            continue

        if in_single_quote:
            out.append(ch)
            if ch == "'" and i + 1 < n and sql[i + 1] == "'":
                out.append("'")
                i += 2
            elif ch == "'":
                in_single_quote = False
                i += 1
            else:
                i += 1
            continue

        if ch == "'":
            in_single_quote = True
            out.append(ch)
            i += 1
            continue

        if ch == "-" and i + 1 < n and sql[i + 1] == "-":
            line_end = sql.find("\n", i)
            if line_end == -1:
                line_end = n
            comment_text = sql[i:line_end]
            m = CONTRACT_COMMENT_RE.match(comment_text.strip())
            if m and m.group(1).strip():
                has_contract = True
            out.extend(" " * (line_end - i))
            i = line_end
            continue

        if ch == "/" and i + 1 < n and sql[i + 1] == "*":
            block_depth = 1
            out.extend((" ", " "))
            i += 2
            continue

        out.append(ch)
        i += 1

    return "".join(out), has_contract


def _line_number(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _max_base_migration_timestamp(repo: Path, base_ref: str) -> str | None:
    proc = _run_git(repo, "ls-tree", "-r", "--name-only", base_ref, "--", "supabase/migrations")
    if proc.returncode != 0:
        return None
    timestamps: list[str] = []
    for raw_path in proc.stdout.splitlines():
        path = Path(raw_path.strip())
        if path.parent.as_posix() != "supabase/migrations":
            continue
        m = MIGRATION_NAME_RE.match(path.name)
        if m:
            timestamps.append(m.group(1))
    return max(timestamps) if timestamps else None


def _is_approved_rewrite(repo: Path, rel_path: str) -> bool:
    approved_blob = APPROVED_REWRITES.get(rel_path)
    if approved_blob is None:
        return False
    proc = _run_git(repo, "rev-parse", f"HEAD:{rel_path}")
    return proc.returncode == 0 and proc.stdout.strip() == approved_blob


def check_repo(repo: Path, base_ref: str) -> list[str]:
    diff_proc = _run_git(
        repo,
        "diff",
        "--name-status",
        f"{base_ref}...HEAD",
        "--",
        "supabase/migrations",
        "supabase/tests",
    )
    if diff_proc.returncode != 0:
        return [
            f"<git>:1: git-diff: unable to diff {base_ref}...HEAD: {diff_proc.stderr.strip()}"
        ]

    errors: list[str] = []
    added_migrations: list[str] = []
    has_test_changes = False

    for line in diff_proc.stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        status = parts[0]
        if len(parts) < 2:
            continue

        if status.startswith(("R", "C")) and len(parts) >= 3:
            old_path, new_path = parts[1], parts[2]
            if old_path.startswith("supabase/migrations/") and status.startswith("R"):
                errors.append(
                    f"{old_path}:1: immutable-history: existing migration was renamed to {new_path}"
                )
            if new_path.startswith("supabase/tests/"):
                has_test_changes = True
            # The destination is a new migration file: run every added-migration check on it.
            if new_path.startswith("supabase/migrations/"):
                added_migrations.append(new_path)
            continue

        rel_path = parts[1]
        if rel_path.startswith("supabase/tests/"):
            # Deleting a test is not a companion test for a schema change.
            if status.startswith(("A", "M")):
                has_test_changes = True
            continue

        if not rel_path.startswith("supabase/migrations/"):
            continue

        if status == "A":
            added_migrations.append(rel_path)
        elif not (status == "M" and _is_approved_rewrite(repo, rel_path)):
            errors.append(
                f"{rel_path}:1: immutable-history: existing migration must not be modified or deleted (status {status})"
            )

    max_base_ts = _max_base_migration_timestamp(repo, base_ref)

    for rel_path in added_migrations:
        path_obj = Path(rel_path)
        if path_obj.parent.as_posix() != "supabase/migrations":
            errors.append(
                f"{rel_path}:1: naming-order: migration files must sit directly under supabase/migrations/"
            )
            continue

        match = MIGRATION_NAME_RE.match(path_obj.name)
        if not match:
            errors.append(
                f"{rel_path}:1: naming-order: filename must match YYYYMMDDHHMMSS_description.sql"
            )
        else:
            ts = match.group(1)
            if max_base_ts is not None and ts <= max_base_ts:
                errors.append(
                    f"{rel_path}:1: naming-order: timestamp {ts} must be greater than base latest {max_base_ts}"
                )

        file_path = repo / rel_path
        if not file_path.is_file():
            continue
        raw_sql = file_path.read_text(encoding="utf-8")
        stripped_sql, has_contract = _strip_sql_comments(raw_sql)

        for pattern, label in DESTRUCTIVE_PATTERNS:
            for m in pattern.finditer(stripped_sql):
                if not has_contract:
                    line_no = _line_number(stripped_sql, m.start())
                    errors.append(
                        f"{rel_path}:{line_no}: expand-contract: {label} requires a '-- contract: <reason>' comment"
                    )

        if not has_test_changes:
            first_schema_line: int | None = None
            for pattern in SCHEMA_OR_POLICY_PATTERNS:
                m = pattern.search(stripped_sql)
                if m is not None:
                    line_no = _line_number(stripped_sql, m.start())
                    if first_schema_line is None or line_no < first_schema_line:
                        first_schema_line = line_no
            if first_schema_line is not None:
                errors.append(
                    f"{rel_path}:{first_schema_line}: policy-tests: public/storage schema or policy change requires changes under supabase/tests/"
                )

        for pattern, message in BYPASS_PATTERNS:
            for m in pattern.finditer(stripped_sql):
                line_no = _line_number(stripped_sql, m.start())
                errors.append(f"{rel_path}:{line_no}: no-bypass: {message}")

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base",
        required=True,
        help="Git base ref to diff migrations against (for example origin/main).",
    )
    args = parser.parse_args(argv)

    errors = check_repo(Path.cwd(), args.base)
    if errors:
        for err in errors:
            print(err)
        return 1

    print("Migration checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
