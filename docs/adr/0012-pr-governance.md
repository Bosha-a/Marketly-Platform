# ADR-0012: Pull Request Governance, CI Aggregation, and Public Repository Hardening

- **Status**: Accepted
- **Date**: 2026-12-11 (amended 2026-12-25: the AI review uses Gemini instead of Claude Code)
- **Deciders**: Repository owner
- **Related Specs**: `001-repo-ci-environments` (Research R4, R6, R7, R8, R9, R10)

## Context

Marketly El Posts is developed in a public GitHub repository with a single owner, AI coding agents, and potential outside fork contributors. GitHub does not allow pull request authors to approve their own pull requests, yet Constitution Article VIII.8, II.10, I.5, and I.8 require:
- Path-aware independent CI checks that never hang required status checks when a path is untouched.
- Automated code review against the Constitution and feature specifications, including enforcing that new direct dependencies or GitHub Actions have an Accepted ADR.
- Mandatory owner sign-off on security-sensitive paths, database migrations/tests, the Constitution, `.github/**`, and dependency manifests—even when the owner authored the pull request.
- Weekly automated dependency updates and a high/critical vulnerability gate with auditable time-limited exceptions.
- Strict fork isolation so untrusted pull request code never accesses repository secrets or write tokens.

## Decision

Implement pull request governance using the following architecture:

1. **Path-Aware CI with `ci-ok` Aggregator (`.github/workflows/ci.yml`)**:
   - Triggered on `pull_request` and `push` to `main` with `permissions: contents: read` and no secret access.
   - `changes` job computes path filters (`web`, `api`, `db`, `contract`, `scripts`, `deps`).
   - Downstream jobs (`web`, `api`, `db`, `contract-drift`, `ci-scripts`, `dependency-audit`) run only when relevant paths change (`dependency-audit` also always runs on `push` to `main`); `secret-scan` always runs.
   - `ci-ok` (`if: always()`) aggregates all jobs, treating `skipped` as success and failing on any `failure` or `cancelled`. Only `ci-ok` is required in the `main` ruleset.
2. **AI Code Review Gate (`.github/workflows/ai-review.yml`)**:
   - Triggered solely on `pull_request_target` with one job posting the `ai-review` commit status on the head SHA.
   - Sends the PR diff, the Constitution and the ADRs as text to the Gemini API (`scripts/ci/gemini_review.py`, model `gemini-helium`). PR files are never checked out or executed, and the model has no tools. Any API failure fails the review.
   - Fork PRs fail with `"Awaiting owner approval (label safe-to-review)"` until the owner adds `safe-to-review`; any fork `synchronize` removes `safe-to-review`.
   - `GEMINI_API_KEY` is stored as both an Actions secret and a Dependabot secret so Dependabot PRs receive a real review.
   - **Trust boundary**: `ai-review` is a **quality gate, not a security boundary** (PR text could attempt prompt injection). All security-sensitive paths and manifests are enforced by `owner-signoff`.
3. **Owner Sign-Off Security Gate (`.github/workflows/owner-signoff.yml`)**:
   - Triggered on `pull_request_target`, checking out only the **base** branch (`scripts/ci/owner_signoff.py`) and never executing PR code.
   - Posts the `owner-signoff` commit status on the head SHA.
   - If protected paths (`.github/owner-protected-paths.txt`, including dependency manifests) changed, requires the `owner-signoff` label applied by a GitHub handle listed in `.github/owners.txt`. Removes the label automatically on every `synchronize` push.
   - `.github/CODEOWNERS` mirrors protected paths for review notifications only.
4. **Dependency Updates and Audit Gate (`.github/dependabot.yml`, `scripts/ci/audit_gate.py`, `.github/workflows/nightly-audit.yml`)**:
   - Dependabot opens weekly (Monday) grouped minor/patch PRs (and individual major PRs) for npm, uv (`apps/api` and `scripts/ci`), and `github-actions`.
   - CI and nightly audits fail on any high or critical vulnerability unless covered by an unexpired (<= 90-day) entry in `.github/audit-exceptions.yml` authored by an owner.
5. **Ruleset & Settings Verifier (`scripts/ci/verify_repo_settings.py`, `.github/workflows/repo-settings.yml`)**:
   - Weekly and manual workflow verifying the `main` ruleset (`ci-ok`, `ai-review`, `owner-signoff`, up-to-date branches, linear history, no bypass actors), secret push protection, private vulnerability reporting, external contributor approval, read-only default `GITHUB_TOKEN`, secrets presence, and the `staging`, `production` and `provider-contract` Environments (each restricted to deployments from `main`).
6. **Pinned Third-Party GitHub Actions (pinned by commit SHA in workflows)**:
   - `actions/checkout`
   - `actions/setup-node`
   - `actions/upload-artifact` (publishes the `live-report` JSON from `.github/workflows/provider-contract.yml`, kept 30 days)
   - `astral-sh/setup-uv`
   - `supabase/setup-cli`
   - `dorny/paths-filter`
   - `actions/dependency-review-action`
   - `gitleaks/gitleaks-action`

## Consequences

- Solo-owner protected changes are securely gated without fighting GitHub's self-approval restriction.
- Fork pull requests cannot exfiltrate `GEMINI_API_KEY` or deployment secrets, nor weaken `owner-signoff` or `ai-review` workflows.
- Adding any new third-party GitHub Action or direct dependency requires updating or adding an Accepted ADR before merge.
- All third-party Actions must be pinned by full commit SHA and updated through Dependabot (`github-actions`).

## Alternatives Considered

- **Workflow-level `paths:` filters**: skips workflows entirely, leaving required checks pending forever on untouched-path PRs.
- **GitHub `CODEOWNERS` enforcement**: blocks self-authored PRs from a solo owner.
- **Dual `pull_request` + `pull_request_target` triggers for AI review**: creates ambiguous duplicate check results on fork PRs.
- **Renovate**: flexible, but requires an external GitHub App installation rather than native Dependabot.
