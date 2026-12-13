# Runbook: Model Catalog Operations

This runbook covers operating the version-controlled AI model catalog (`apps/api/app/providers/models.toml`), running the live provider contract suite, enabling new models, and retiring models (`FR-001`, `FR-002`, `FR-008`, `FR-009`, `SC-001`).

## 1. GitHub `provider-contract` Environment Setup

1. Create a GitHub Environment named `provider-contract` (do **not** reuse `staging` or `production` secrets, and never use end-user keys). Set its **deployment branch policy to `main` only**. Without it, anyone who can dispatch the workflow on an unreviewed branch would run that branch's code with the test keys. `scripts/ci/verify_repo_settings.py` checks this weekly.
2. Store two dedicated project-owned test-account secrets in `provider-contract`:
   - `CONTRACT_GEMINI_KEY`
   - `CONTRACT_OPENAI_KEY`
3. Both secrets are registered with `app.logging.register_secret` at test session startup so they are scrubbed if ever echoed. Missing keys cause that provider's models to be marked `skipped` (never `pass`).

## 2. Running the Live Suite on Demand

- **GitHub Actions**: Run **Actions → Provider Contract Suite → Run workflow** (`workflow_dispatch`). It executes `.github/workflows/provider-contract.yml` nightly at `03:00 UTC`, on demand, and via `workflow_call` from the release pipeline.
- **Locally** (from `apps/api/`):
  ```powershell
  $env:CONTRACT_GEMINI_KEY = "<test key>"
  $env:CONTRACT_OPENAI_KEY = "<test key>"
  uv run pytest -m live tests/live/test_provider_contract.py --live-report live-report.json
  ```
- Inspect `live-report.json` (or the `live-report` workflow artifact, retained for 30 days) and verify `"eligible": true` for every model you intend to enable.
- **What turns the run red:** only an *enabled* model that isn't eligible (failed, skipped because a secret is missing, or not run). Failing *disabled* models show as `xfail` and as `eligible: false` in the report. To check a local report the same way CI does: `uv run python -m tests.live.report live-report.json --gate`.

## 3. Enabling a Model

A model may only be enabled after its capabilities are verified against official provider documentation and an `eligible: true` live contract run passes:

1. Confirm a passing (`eligible: true`) run of `provider-contract.yml` for the target model ID within the last **7 days** (`SC-001`).
2. Verify the entry's `doc_url` (official `https://` documentation page), `kind`, and `aspect_ratios` (`1:1`, `4:5`, `1.91:1` for image models; empty for text models).
3. Open a pull request editing `apps/api/app/providers/models.toml`:
   - Set `enabled = true`
   - Set `verified_at = YYYY-MM-DD` (the run date, not in the future)
   - Update or keep the `doc_url` and add a brief comment referencing the evidence run
   - Link the passing `provider-contract.yml` run in the PR description
4. Because `apps/api/app/providers/**` is an owner-protected path, the PR requires the `owner-signoff` label and green CI unit checks (`test_catalog.py`).

## 4. Retiring a Model

When a provider deprecates or retires a model:

1. In the **same pull request**, remove the `[[models]]` table for that model ID from `apps/api/app/providers/models.toml` and add the ID to `RETIRED_MODEL_IDS` in `apps/api/app/providers/catalog.py`. Doing only one of the two leaves a catalog the API refuses to load. This also applies to the four initial models: a retired ID is no longer required.
2. To contain a problem before that PR merges, set `enabled = false` on the row and redeploy.
3. Obtain `owner-signoff` and merge via pull request.

## 5. Release Gate Rule (`SC-001`)

Before promoting a release to production:

- Every model with `enabled = true` in `apps/api/app/providers/models.toml` must have a green (`eligible: true`) live contract run within the last **7 days**, and the release pipeline (`provider-contract.yml` via `workflow_call`) must pass before promotion proceeds.
