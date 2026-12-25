"""Tests for scripts/ci/check_migrations.py against temporary git repositories."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "check_migrations.py"


def _git(repo: Path, *args: str) -> None:
    proc = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"git {' '.join(args)} failed: {proc.stderr}"


def _init_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")

    mig = repo / "supabase" / "migrations" / "20261212000100_init.sql"
    mig.parent.mkdir(parents=True)
    mig.write_text(
        "create table public.brand_kits (id uuid primary key);\n",
        encoding="utf-8",
    )
    test_file = repo / "supabase" / "tests" / "000_init.test.sql"
    test_file.parent.mkdir(parents=True)
    test_file.write_text("select 1;\n", encoding="utf-8")

    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    _git(repo, "checkout", "-b", "feat")
    return repo


def _run_check(repo: Path, base: str = "main") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT_PATH), "--base", base],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )


def test_modifying_existing_migration_fails(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    (repo / "supabase" / "migrations" / "20261212000100_init.sql").write_text(
        "-- modified\ncreate table public.brand_kits (id uuid primary key);\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "modify base migration")

    res = _run_check(repo)
    assert res.returncode == 1
    assert "immutable-history" in res.stdout or "immutable" in res.stdout.lower()


@pytest.mark.parametrize(
    "name",
    [
        "20261212003000_brand_assets_api_only_writes.sql",
        "20261212006000_generation_safeguards.sql",
    ],
)
def test_approved_rewrite_passes_only_with_its_exact_content(tmp_path: Path, name: str) -> None:
    source = Path(__file__).resolve().parents[3] / "supabase" / "migrations" / name
    approved = source.read_bytes().replace(b"\r\n", b"\n")
    repo = _init_repo(tmp_path)
    target = repo / "supabase" / "migrations" / name
    _git(repo, "checkout", "main")
    target.write_bytes(b"select 1;\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "original migration")
    _git(repo, "checkout", "-B", "feat")

    target.write_bytes(approved)
    _git(repo, "commit", "-am", "approved rewrite")
    res = _run_check(repo)
    assert res.returncode == 0, res.stdout + res.stderr

    target.write_bytes(approved + b"-- one more edit\n")
    _git(repo, "commit", "-am", "further edit")
    res = _run_check(repo)
    assert res.returncode == 1
    assert "immutable-history" in res.stdout

    target.unlink()
    _git(repo, "commit", "-am", "delete")
    res = _run_check(repo)
    assert res.returncode == 1
    assert "immutable-history" in res.stdout


def test_bad_filename_and_older_timestamp_fail(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    (repo / "supabase" / "migrations" / "bad-name.sql").write_text(
        "-- comment only\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "bad name")

    res = _run_check(repo)
    assert res.returncode == 1
    assert "bad-name.sql" in res.stdout

    repo2 = _init_repo(tmp_path / "older")
    (repo2 / "supabase" / "migrations" / "20261212000050_older.sql").write_text(
        "create index on public.brand_kits (id);\n",
        encoding="utf-8",
    )
    _git(repo2, "add", ".")
    _git(repo2, "commit", "-m", "older timestamp")

    res2 = _run_check(repo2)
    assert res2.returncode == 1
    assert "20261212000050_older.sql" in res2.stdout


def test_drop_column_requires_contract_marker(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    mig = repo / "supabase" / "migrations" / "20261212000200_drop.sql"
    mig.write_text(
        "alter table public.brand_kits drop column legacy;\n",
        encoding="utf-8",
    )
    (repo / "supabase" / "tests" / "010_drop.test.sql").write_text(
        "select 1;\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "drop without contract")

    res = _run_check(repo)
    assert res.returncode == 1
    assert "contract" in res.stdout.lower()

    mig.write_text(
        "-- contract: legacy column unused after release 2026.12\n"
        "alter table public.brand_kits drop column legacy;\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "drop with contract")

    res2 = _run_check(repo)
    assert res2.returncode == 0, res2.stdout + res2.stderr
    assert "Migration checks passed." in res2.stdout


def test_create_table_without_tests_fails_then_passes_with_test(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    (repo / "supabase" / "migrations" / "20261212000200_new_table.sql").write_text(
        "create table public.x (id uuid primary key);\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "create table without test")

    res = _run_check(repo)
    assert res.returncode == 1
    assert "20261212000200_new_table.sql" in res.stdout

    (repo / "supabase" / "tests" / "010_x.test.sql").write_text(
        "select 1;\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add test")

    res2 = _run_check(repo)
    assert res2.returncode == 0, res2.stdout + res2.stderr


def test_alter_table_without_tests_fails(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    (repo / "supabase" / "migrations" / "20261212000200_alter_kits.sql").write_text(
        "alter table public.brand_kits add column x text;\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "alter brand_kits without test")

    res = _run_check(repo)
    assert res.returncode == 1
    assert "20261212000200_alter_kits.sql" in res.stdout


@pytest.mark.parametrize(
    "sql_snippet",
    [
        "create policy p_anon on public.brand_kits for select to anon using (auth.uid() is not null);",
        "create policy p_true on public.brand_kits for select to authenticated using (true);",
        "grant select on public.brand_kits to anon;",
        "alter role authenticated bypassrls;",
        "alter table public.brand_kits disable row level security;",
        "grant select on public.brand_kits to public;",
        "alter default privileges in schema public grant select on tables to anon, public;",
    ],
)
def test_bypass_patterns_fail(tmp_path: Path, sql_snippet: str) -> None:
    repo = _init_repo(tmp_path)
    (repo / "supabase" / "migrations" / "20261212000200_bad_policy.sql").write_text(
        f"{sql_snippet}\n",
        encoding="utf-8",
    )
    (repo / "supabase" / "tests" / "010_bad.test.sql").write_text(
        "select 1;\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "unsafe sql")

    res = _run_check(repo)
    assert res.returncode == 1
    assert "no-bypass" in res.stdout or "bypass" in res.stdout.lower()


def test_clean_additive_migration_with_test_passes(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    (repo / "supabase" / "migrations" / "20261212000200_clean.sql").write_text(
        "-- revoke from anon in comments or SQL is fine: create policy p on public.brand_kits\n"
        "create table public.widgets (\n"
        "  id uuid primary key,\n"
        "  user_id uuid not null\n"
        ");\n"
        "alter table public.widgets enable row level security;\n"
        "revoke all on table public.widgets from public, anon, authenticated;\n"
        "create policy widgets_select_own on public.widgets\n"
        "  for select to authenticated using (user_id = (select auth.uid()));\n"
        "grant select on public.widgets to authenticated;\n"
        "alter default privileges for role postgres in schema public\n"
        "  revoke truncate, references, trigger, maintain on tables from authenticated;\n",
        encoding="utf-8",
    )
    (repo / "supabase" / "tests" / "010_widgets.test.sql").write_text(
        "select 1;\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "clean additive migration")

    res = _run_check(repo)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "Migration checks passed." in res.stdout


def test_column_rename_without_column_keyword_requires_contract_marker(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    (repo / "supabase" / "migrations" / "20261212000200_rename.sql").write_text(
        "alter table public.brand_kits rename id to kit_id;\n",
        encoding="utf-8",
    )
    (repo / "supabase" / "tests" / "010_rename.test.sql").write_text("select 1;\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "rename column")

    res = _run_check(repo)
    assert res.returncode == 1
    assert "expand-contract" in res.stdout


@pytest.mark.parametrize(
    "sql_snippet",
    [
        "create table widgets (id uuid primary key);",
        "alter table brand_kits add column x text;",
    ],
)
def test_unqualified_table_changes_land_in_public_and_need_tests(
    tmp_path: Path, sql_snippet: str
) -> None:
    repo = _init_repo(tmp_path)
    (repo / "supabase" / "migrations" / "20261212000200_unqualified.sql").write_text(
        f"{sql_snippet}\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "unqualified table change without tests")

    res = _run_check(repo)
    assert res.returncode == 1
    assert "policy-tests" in res.stdout


@pytest.mark.parametrize(
    "sql_snippet",
    [
        "create policy p on brand_kits for select to authenticated using (auth.uid() = id);",
        "alter policy p on brand_kits using (auth.uid() = id);",
    ],
)
def test_unqualified_policy_changes_need_tests(tmp_path: Path, sql_snippet: str) -> None:
    repo = _init_repo(tmp_path)
    (repo / "supabase" / "migrations" / "20261212000200_policy.sql").write_text(
        f"{sql_snippet}\n", encoding="utf-8"
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "unqualified policy without tests")

    res = _run_check(repo)
    assert res.returncode == 1
    assert "policy-tests" in res.stdout


@pytest.mark.parametrize(
    "sql_snippet",
    [
        "alter table public.brand_kits drop id;",
        "alter table public.brand_kits drop if exists id;",
        "alter table public.brand_kits alter id type text;",
        "alter table public.brand_kits alter id set data type text;",
    ],
)
def test_destructive_forms_without_column_keyword_need_contract(
    tmp_path: Path, sql_snippet: str
) -> None:
    repo = _init_repo(tmp_path)
    (repo / "supabase" / "migrations" / "20261212000200_destructive.sql").write_text(
        f"{sql_snippet}\n", encoding="utf-8"
    )
    (repo / "supabase" / "tests" / "010_x.test.sql").write_text("select 1;\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "destructive without column keyword")

    res = _run_check(repo)
    assert res.returncode == 1
    assert "expand-contract" in res.stdout


def test_non_destructive_alter_column_drops_pass(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    (repo / "supabase" / "migrations" / "20261212000200_defaults.sql").write_text(
        "alter table public.brand_kits alter column id drop default;\n"
        "alter table public.brand_kits alter id drop not null;\n"
        "alter table public.brand_kits drop constraint if exists some_check;\n",
        encoding="utf-8",
    )
    (repo / "supabase" / "tests" / "010_x.test.sql").write_text("select 1;\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "non-destructive drops")

    res = _run_check(repo)
    assert res.returncode == 0, res.stdout


def test_deleting_a_test_file_does_not_count_as_policy_tests(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    (repo / "supabase" / "tests" / "000_init.test.sql").unlink()
    (repo / "supabase" / "migrations" / "20261212000200_widgets.sql").write_text(
        "create table public.widgets (id uuid primary key);\n", encoding="utf-8"
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "new table, deleted test")

    res = _run_check(repo)
    assert res.returncode == 1
    assert "policy-tests" in res.stdout


def test_renamed_migration_destination_is_still_checked(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _git(
        repo,
        "mv",
        "supabase/migrations/20261212000100_init.sql",
        "supabase/migrations/20261212000300_moved.sql",
    )
    moved = repo / "supabase" / "migrations" / "20261212000300_moved.sql"
    moved.write_text(
        moved.read_text(encoding="utf-8") + "grant select on public.brand_kits to anon;\n",
        encoding="utf-8",
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "rename and edit migration")

    res = _run_check(repo)
    assert res.returncode == 1
    assert "immutable-history" in res.stdout
    assert "20261212000300_moved.sql" in res.stdout and "no-bypass" in res.stdout

