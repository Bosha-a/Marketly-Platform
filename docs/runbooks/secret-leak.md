# Runbook: Secret Leak Response

Because this repository is public, any secret, API key, token, or credential committed to Git history—even on a feature branch or immediately amended—is **publicly exposed**. Deleting a commit or rewriting history never revokes an exposed secret.

## Immediate Response Order (Rotate First, Purge Second)

### 1. Rotate & Revoke Immediately (Within Minutes)

Identify which secret was exposed and rotate/revoke it at its provider before doing anything else:

- **`GEMINI_API_KEY`**: Revoke the exposed key in Google AI Studio, generate a replacement key, and update both the Actions repository secret and the Dependabot repository secret (`GEMINI_API_KEY`).
- **`SUPABASE_SERVICE_ROLE_KEY` / `SUPABASE_ANON_KEY` / `SUPABASE_JWT_SECRET`**: Rotate the key/JWT secret in the affected Supabase project (`staging` or `production`) and update the corresponding GitHub Environment and Railway/Vercel secrets.
- **`DATABASE_URL`**: Rotate the Postgres database password in Supabase and update the affected environment secrets.
- **`SENTRY_DSN` / Hosting Tokens (Vercel, Railway)**: Revoke and regenerate the affected token/DSN in the provider dashboard and update environment secrets.
- **User BYOK Provider Keys (OpenAI / Gemini)**: Never stored in repo; if a test/project key was committed, revoke it immediately in the OpenAI or Google AI Studio console.

### 2. Audit for Unauthorized Access

- Inspect provider billing/usage logs, Supabase auth/audit logs, and GitHub security logs from the time of commit onward.
- Verify no unauthorized data access or quota consumption occurred.

### 3. Purge from Git History

Only **after** rotation is complete and verified:

1. Remove the secret from the working tree and ensure `.gitignore` / `.gitleaks.toml` prevents recurrence.
2. Rewrite Git history with `git filter-repo` (preferred) or BFG Repo-Cleaner to purge the committed blob across all branches and tags.
3. Coordinate with the repository owner to force-push cleaned refs (temporarily pausing branch deletion/force-push rules only if explicitly authorized, then re-enabling immediately and verifying with `verify_repo_settings.py`).
4. Close the GitHub Secret Scanning alert as **Revoked** and document the incident summary without including the secret value.
