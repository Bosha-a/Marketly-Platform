from __future__ import annotations

from dataclasses import dataclass

from verify_repo_settings import RepoSettingsSnapshot, verify_snapshot


def _compliant_snapshot() -> RepoSettingsSnapshot:
    return RepoSettingsSnapshot(
        rulesets=[
            {
                "id": 1,
                "name": "main-protection",
                "enforcement": "active",
                "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
                "bypass_actors": [],
                "rules": [
                    {
                        "type": "pull_request",
                        "parameters": {"required_approving_review_count": 0},
                    },
                    {
                        "type": "required_status_checks",
                        "parameters": {
                            "strict_required_status_checks_policy": True,
                            "required_status_checks": [
                                {"context": "ci-ok"},
                                {"context": "ai-review"},
                                {"context": "owner-signoff"},
                            ],
                        },
                    },
                    {"type": "required_linear_history"},
                    {"type": "non_fast_forward"},
                    {"type": "deletion"},
                ],
            }
        ],
        repo={
            "security_and_analysis": {
                "secret_scanning": {"status": "enabled"},
                "secret_scanning_push_protection": {"status": "enabled"},
            }
        },
        vulnerability_reporting_enabled=True,
        fork_pr_approval_policy="all_external_contributors",
        default_workflow_permissions="read",
        actions_secrets={"ANTHROPIC_API_KEY"},
        dependabot_secrets={"ANTHROPIC_API_KEY"},
        environments={
            "staging": {
                "name": "staging",
                "deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True},
                "branch_policies": ["main"],
                "reviewers": [],
            },
            "production": {
                "name": "production",
                "deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True},
                "branch_policies": ["main"],
                "reviewers": [{"type": "User", "id": 123}],
            },
            "provider-contract": {
                "name": "provider-contract",
                "deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True},
                "branch_policies": ["main"],
                "reviewers": [],
            },
        },
    )


def test_compliant_repository_passes() -> None:
    errors = verify_snapshot(_compliant_snapshot())
    assert errors == []


def test_missing_required_status_check_fails_and_names_it() -> None:
    snap = _compliant_snapshot()
    checks = snap.rulesets[0]["rules"][1]["parameters"]["required_status_checks"]
    snap.rulesets[0]["rules"][1]["parameters"]["required_status_checks"] = [
        c for c in checks if c["context"] != "owner-signoff"
    ]

    errors = verify_snapshot(snap)
    assert any("owner-signoff" in err for err in errors)


def test_bypass_actor_fails_and_names_setting() -> None:
    snap = _compliant_snapshot()
    snap.rulesets[0]["bypass_actors"] = [{"actor_id": 5, "actor_type": "RepositoryRole"}]

    errors = verify_snapshot(snap)
    assert any("bypass_actors" in err for err in errors)


def test_push_protection_off_fails_and_names_setting() -> None:
    snap = _compliant_snapshot()
    snap.repo["security_and_analysis"]["secret_scanning_push_protection"]["status"] = "disabled"

    errors = verify_snapshot(snap)
    assert any("secret_scanning_push_protection" in err for err in errors)


def test_missing_production_reviewer_fails_and_names_environment() -> None:
    snap = _compliant_snapshot()
    snap.environments["production"]["reviewers"] = []

    errors = verify_snapshot(snap)
    assert any("production" in err and "reviewer" in err.lower() for err in errors)


def test_missing_anthropic_key_in_actions_or_dependabot_fails() -> None:
    snap_actions = _compliant_snapshot()
    snap_actions.actions_secrets = set()
    errors_actions = verify_snapshot(snap_actions)
    assert any("ANTHROPIC_API_KEY" in err and "Actions" in err for err in errors_actions)

    snap_dep = _compliant_snapshot()
    snap_dep.dependabot_secrets = set()
    errors_dep = verify_snapshot(snap_dep)
    assert any("ANTHROPIC_API_KEY" in err and "Dependabot" in err for err in errors_dep)


def test_missing_staging_environment_or_non_main_branch_fails() -> None:
    snap_missing = _compliant_snapshot()
    del snap_missing.environments["staging"]
    assert any("staging" in err for err in verify_snapshot(snap_missing))

    snap_branch = _compliant_snapshot()
    snap_branch.environments["staging"]["branch_policies"] = ["main", "develop"]
    assert any("staging" in err and "main" in err for err in verify_snapshot(snap_branch))


def test_unreadable_setting_is_reported_not_treated_as_missing() -> None:
    snapshot = _compliant_snapshot()
    snapshot.api_errors.append("Dependabot secret names (HTTP 403 from /repos/o/r/dependabot/secrets)")
    errors = verify_snapshot(snapshot)
    assert any(e.startswith("Could not verify: Dependabot secret names (HTTP 403") for e in errors)


def test_provider_contract_environment_must_exist_and_be_main_only() -> None:
    snap_missing = _compliant_snapshot()
    del snap_missing.environments["provider-contract"]
    assert any("provider-contract" in err for err in verify_snapshot(snap_missing))

    snap_branch = _compliant_snapshot()
    snap_branch.environments["provider-contract"]["branch_policies"] = ["main", "feature/*"]
    assert any("provider-contract" in err and "main" in err for err in verify_snapshot(snap_branch))
