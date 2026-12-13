"""Verify GitHub repository rulesets, security settings, secrets, and Environments."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Any

import httpx

REQUIRED_CHECKS = ("ci-ok", "ai-review", "owner-signoff")


# Every environment holding secrets must only release them to deployments from `main`.
# `provider-contract` holds project-owned provider test keys used by provider-contract.yml.
VERIFIED_ENVIRONMENTS: tuple[str, ...] = ("staging", "production", "provider-contract")
# The only accepted deployment policy: one *branch* rule named main. A tag rule named main
# would release the secrets to a tag, so the policy type is checked, not just the name.
REQUIRED_DEPLOYMENT_POLICIES: list[dict[str, str]] = [{"name": "main", "type": "branch"}]


@dataclass
class RepoSettingsSnapshot:
    """Collected GitHub repository settings state for verification."""

    rulesets: list[dict[str, Any]]
    repo: dict[str, Any]
    vulnerability_reporting_enabled: bool
    fork_pr_approval_policy: str
    default_workflow_permissions: str
    actions_secrets: set[str]
    dependabot_secrets: set[str]
    environments: dict[str, dict[str, Any]]
    # Settings the token could not read. Each is reported as drift, never as "not set".
    api_errors: list[str] = field(default_factory=list)


def _find_default_branch_ruleset(rulesets: list[dict[str, Any]]) -> dict[str, Any] | None:
    for rs in rulesets:
        if rs.get("enforcement") != "active":
            continue
        include = rs.get("conditions", {}).get("ref_name", {}).get("include", [])
        if "~DEFAULT_BRANCH" in include or "refs/heads/main" in include:
            return rs
    return None


def verify_snapshot(snapshot: RepoSettingsSnapshot) -> list[str]:
    """Validate repository settings against contracts/required-checks.md."""
    errors: list[str] = [f"Could not verify: {err}" for err in snapshot.api_errors]

    ruleset = _find_default_branch_ruleset(snapshot.rulesets)
    if ruleset is None:
        errors.append("Missing active ruleset targeting ~DEFAULT_BRANCH.")
    else:
        if ruleset.get("bypass_actors"):
            errors.append("Ruleset bypass_actors must be empty (no bypass actors allowed).")

        rules = {rule.get("type"): rule for rule in ruleset.get("rules", []) if isinstance(rule, dict)}

        pr_rule = rules.get("pull_request")
        if pr_rule is None:
            errors.append("Ruleset must require a pull_request before merge.")
        else:
            approvals = pr_rule.get("parameters", {}).get("required_approving_review_count")
            if approvals != 0:
                errors.append(
                    f"Ruleset pull_request required_approving_review_count must be 0 (got {approvals})."
                )

        checks_rule = rules.get("required_status_checks")
        if checks_rule is None:
            errors.append("Ruleset must enable required_status_checks.")
        else:
            params = checks_rule.get("parameters", {})
            if not params.get("strict_required_status_checks_policy"):
                errors.append(
                    "Ruleset strict_required_status_checks_policy (up-to-date branch) must be true."
                )
            contexts = {
                str(item.get("context"))
                for item in params.get("required_status_checks", [])
                if isinstance(item, dict)
            }
            for expected in REQUIRED_CHECKS:
                if expected not in contexts:
                    errors.append(f"Missing required status check in ruleset: {expected}")

        for rule_type in ("required_linear_history", "non_fast_forward", "deletion"):
            if rule_type not in rules:
                errors.append(f"Ruleset must enforce rule: {rule_type}")

    sec = snapshot.repo.get("security_and_analysis", {})
    if sec.get("secret_scanning", {}).get("status") != "enabled":
        errors.append("Repository secret_scanning must be enabled.")
    if sec.get("secret_scanning_push_protection", {}).get("status") != "enabled":
        errors.append("Repository secret_scanning_push_protection must be enabled.")

    if not snapshot.vulnerability_reporting_enabled:
        errors.append("Private vulnerability reporting must be enabled.")

    if snapshot.fork_pr_approval_policy != "all_external_contributors":
        errors.append(
            "Actions fork pull request approval must be set to all_external_contributors "
            f"(got {snapshot.fork_pr_approval_policy!r})."
        )

    if snapshot.default_workflow_permissions != "read":
        errors.append(
            "Actions default_workflow_permissions must be 'read' "
            f"(got {snapshot.default_workflow_permissions!r})."
        )

    if "ANTHROPIC_API_KEY" not in snapshot.actions_secrets:
        errors.append("Secret ANTHROPIC_API_KEY is missing from Actions repository secrets.")
    if "ANTHROPIC_API_KEY" not in snapshot.dependabot_secrets:
        errors.append("Secret ANTHROPIC_API_KEY is missing from Dependabot repository secrets.")

    for env_name in VERIFIED_ENVIRONMENTS:
        env_cfg = snapshot.environments.get(env_name)
        if env_cfg is None:
            errors.append(f"Missing GitHub Environment: {env_name}")
            continue
        branch_policies = env_cfg.get("branch_policies") or []
        dep_policy = env_cfg.get("deployment_branch_policy") or {}
        if (
            not dep_policy.get("custom_branch_policies")
            or branch_policies != REQUIRED_DEPLOYMENT_POLICIES
        ):
            errors.append(
                f"GitHub Environment '{env_name}' must restrict deployments to the 'main' branch "
                f"only (got {branch_policies!r})."
            )
        if env_name == "production":
            reviewers = env_cfg.get("reviewers") or []
            if not reviewers:
                errors.append(
                    "GitHub Environment 'production' must configure at least one required reviewer."
                )

    return errors


def _resolve_token() -> str:
    token = (
        os.environ.get("REPO_SETTINGS_TOKEN")
        or os.environ.get("GITHUB_TOKEN")
        or os.environ.get("GH_TOKEN")
    )
    if token:
        return token
    proc = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=False)
    if proc.returncode == 0 and proc.stdout.strip():
        return proc.stdout.strip()
    raise RuntimeError("Set GITHUB_TOKEN / GH_TOKEN or authenticate with `gh auth login`.")


def fetch_snapshot(repo: str, token: str, api_url: str = "https://api.github.com") -> RepoSettingsSnapshot:
    """Fetch live GitHub repository settings via REST API."""
    client = httpx.Client(
        base_url=api_url.rstrip("/"),
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        timeout=30.0,
    )

    api_errors: list[str] = []

    def get_json(path: str, what: str, *, absent_ok: bool = False) -> Any:
        """GET a settings endpoint. 404 means "not configured" only where absent_ok is set;
        any other failure (for example 403 for a token without permission) is an error."""
        resp = client.get(path)
        if resp.status_code == 200:
            return resp.json()
        if absent_ok and resp.status_code == 404:
            return None
        api_errors.append(f"{what} (HTTP {resp.status_code} from {path})")
        return None

    repo_data = get_json(f"/repos/{repo}", "repository settings") or {}
    rulesets_summary = get_json(f"/repos/{repo}/rulesets", "rulesets") or []
    rulesets: list[dict[str, Any]] = []
    for rs in rulesets_summary:
        if isinstance(rs, dict) and "id" in rs:
            detail = get_json(f"/repos/{repo}/rulesets/{rs['id']}", f"ruleset {rs['id']}")
            if isinstance(detail, dict):
                rulesets.append(detail)

    pvr = get_json(
        f"/repos/{repo}/private-vulnerability-reporting", "private vulnerability reporting"
    )
    pvr_enabled = isinstance(pvr, dict) and bool(pvr.get("enabled"))

    fork = get_json(
        f"/repos/{repo}/actions/permissions/fork-pr-contributor-approval",
        "fork pull request approval policy",
    )
    fork_policy = str(fork.get("approval_policy", "")) if isinstance(fork, dict) else ""

    wf_perm = get_json(
        f"/repos/{repo}/actions/permissions/workflow", "default workflow permissions"
    )
    default_perms = (
        str(wf_perm.get("default_workflow_permissions", "")) if isinstance(wf_perm, dict) else ""
    )

    actions = get_json(f"/repos/{repo}/actions/secrets", "Actions secret names")
    actions_secrets = (
        {str(s["name"]) for s in actions.get("secrets", [])} if isinstance(actions, dict) else set()
    )

    dep = get_json(f"/repos/{repo}/dependabot/secrets", "Dependabot secret names")
    dependabot_secrets = (
        {str(s["name"]) for s in dep.get("secrets", [])} if isinstance(dep, dict) else set()
    )

    environments: dict[str, dict[str, Any]] = {}
    for env_name in VERIFIED_ENVIRONMENTS:
        env_data = get_json(
            f"/repos/{repo}/environments/{env_name}", f"environment {env_name}", absent_ok=True
        )
        if not isinstance(env_data, dict):
            continue
        bp = get_json(
            f"/repos/{repo}/environments/{env_name}/deployment-branch-policies",
            f"environment {env_name} branch policies",
            absent_ok=True,
        )
        # Keep each policy's type: GitHub allows "branch" and "tag" rules with the same name.
        # An absent type is a branch rule (the API's default).
        branch_policies = (
            [
                {"name": str(p["name"]), "type": str(p.get("type") or "branch")}
                for p in bp.get("branch_policies", [])
            ]
            if isinstance(bp, dict)
            else []
        )
        reviewers: list[Any] = []
        for rule in env_data.get("protection_rules", []):
            if rule.get("type") == "required_reviewers":
                reviewers.extend(rule.get("reviewers", []))
        env_data["branch_policies"] = branch_policies
        env_data["reviewers"] = reviewers
        environments[env_name] = env_data

    return RepoSettingsSnapshot(
        rulesets=rulesets,
        repo=repo_data,
        vulnerability_reporting_enabled=pvr_enabled,
        fork_pr_approval_policy=fork_policy,
        default_workflow_permissions=default_perms,
        actions_secrets=actions_secrets,
        dependabot_secrets=dependabot_secrets,
        environments=environments,
        api_errors=api_errors,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify GitHub repository security and rulesets.")
    parser.add_argument("--repo", required=True, help="Repository in owner/name format")
    args = parser.parse_args(argv)

    token = _resolve_token()
    snapshot = fetch_snapshot(args.repo, token)
    errors = verify_snapshot(snapshot)
    if errors:
        print("Repository settings drift detected:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print("Repository settings verification passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
