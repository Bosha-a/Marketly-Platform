# Runbook: Environments & Secret Inventory

Marketly El Posts maintains three isolated environments (`development`, `staging`, `production`). No secret values, personal data, or internal hostnames are recorded in this document (`FR-008`, `FR-013`, `FR-014`).

## Environment Matrix

| Field | `development` | `staging` | `production` |
| --- | --- | --- | --- |
| `database_project` | Local Supabase CLI stack | `marketly-supabase-staging` | `marketly-supabase-production` |
| `api_service` | Local Uvicorn (`127.0.0.1:8000`) | `marketly-api-staging` (Railway) | `marketly-api-production` (Railway) |
| `web_environment` | Local `next dev` (`localhost:3000`) | Vercel Preview & Staging | Vercel Production |
| `data_policy` | `synthetic` | `synthetic` | `real` |
| `public_signup` | N/A (local `seed.sql` user) | `false` (sign-up disabled) | `true` |
| `deploy_branch` | Any local branch | `main` only | `main` only |

**Invariants**:
- No production data is ever copied to `staging` or `development`.
- No secret value is shared across environments.
- Staging uses only synthetic accounts (`*@test.marketly.invalid`) and project-owned test provider keys.

## Secret Inventory (Names Only)

### Repository-Level CI Governance Secrets

| Secret Name | Scope | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | GitHub **Actions** repository secret | Gemini AI code review (`ai-review.yml`) |
| `GEMINI_API_KEY` | GitHub **Dependabot** repository secret | Enables `ai-review.yml` on weekly Dependabot PRs |
| `REPO_SETTINGS_TOKEN` | GitHub **Actions** repository secret | Read-only fine-grained token for the weekly settings verifier (`repo-settings.yml`) |

### `staging` GitHub Environment Secrets (`main` branch only)

- `SUPABASE_URL`
- `SUPABASE_ANON_KEY`
- `SUPABASE_SERVICE_ROLE_KEY`
- `DATABASE_URL`
- `DATABASE_SSL_ROOT_CERT` (PEM text of the Supabase project's root certificate, from Project Settings → Database → SSL; the API refuses a non-local `DATABASE_URL` without it, because provider keys travel over that connection)
- `SUPABASE_JWT_SECRET`
- `RAILWAY_TOKEN`
- `VERCEL_TOKEN`
- `TEST_OPENAI_API_KEY`
- `TEST_GEMINI_API_KEY`
- `STAGING_SEED_PASSWORD` (shared password of the synthetic test accounts, so testers can sign in)

### `production` GitHub Environment Secrets (`main` branch only, owner required reviewer)

- `SUPABASE_URL`
- `SUPABASE_ANON_KEY`
- `SUPABASE_SERVICE_ROLE_KEY`
- `DATABASE_URL`
- `DATABASE_SSL_ROOT_CERT` (PEM text of the Supabase project's root certificate, from Project Settings → Database → SSL; the API refuses a non-local `DATABASE_URL` without it, because provider keys travel over that connection)
- `SUPABASE_JWT_SECRET`
- `RAILWAY_TOKEN`
- `VERCEL_TOKEN`
- `SENTRY_DSN`

### `provider-contract` GitHub Environment Secrets (nightly & release contract suite)

- `CONTRACT_GEMINI_KEY` (project-owned Gemini test account key used only by `.github/workflows/provider-contract.yml`)
- `CONTRACT_OPENAI_KEY` (project-owned OpenAI test account key used only by `.github/workflows/provider-contract.yml`)

## Setup Procedure

### 1. GitHub Environments

1. Create `staging` Environment with deployment branch policy restricted to `main`.
2. Create `production` Environment with deployment branch policy restricted to `main` and the repository owner added as a **required reviewer**.
3. Create `provider-contract` Environment with deployment branch policy restricted to `main`, for `.github/workflows/provider-contract.yml` (nightly `03:00 UTC`, `workflow_dispatch`, and `workflow_call`) with `CONTRACT_GEMINI_KEY` and `CONTRACT_OPENAI_KEY`.
4. Store environment-scoped secrets in their respective GitHub Environments (never as repository-level secrets).
5. Store `GEMINI_API_KEY` in both **Actions secrets** and **Dependabot secrets**.

### 2. Supabase Projects (`staging` & `production`)

1. Create two separate Supabase projects (`marketly-supabase-staging` and `marketly-supabase-production`).
2. On **staging**, disable **Allow new users to sign up** in **Authentication → Providers / Sign In**.
3. Seed synthetic staging accounts using `.github/workflows/seed-staging.yml` (`workflow_dispatch`, `staging` environment).

### 3. Railway & Vercel

1. Create separate Railway services (`marketly-api-staging`, `marketly-api-production`) with isolated environment variables.
2. Bind Vercel Preview and Staging deployments to the staging Railway API and staging Supabase project; bind Vercel Production to production services.


### 4. Hosted Auth Settings (Once Per Project)

Configure the following in **Authentication** for both `marketly-supabase-staging` and `marketly-supabase-production`:

1. Enable **Confirm email** (`enable_confirmations = true`). `supabase/config.jsonc` only configures the local stack, so set the same values here:
   - **Minimum password length** `10`, **Password requirements** letters and digits.
   - **Secure password change** and **Require current password when updating** on.
   - **Access token expiry** `900` seconds.
   - **Leaked password protection** on, if the plan includes it.
2. Set **Site URL** to that environment's bare origin, `https://<domain>` (no path, no wildcard).
3. Add `https://<domain>/**` to **Redirect URLs**. This is a separate setting: the Site URL is the default link target, and the Redirect URLs are the allowlist for `redirect_to`.
4. Paste both email templates from `supabase/templates/confirmation.html` and `supabase/templates/recovery.html` into the Auth email template editor.
5. Verify that JWT signing keys are asymmetric (`ES256` or `RS256` in `GET <SUPABASE_URL>/auth/v1/.well-known/jwks.json`), and record the signing mode per environment in `docs/adr/0010-auth-signing-and-session.md`.

### 5. Rolling Back Auth Email Changes

Confirmation and recovery emails link to `/auth/confirm` on the web app (`supabase/templates/*.html`). Links already sent keep pointing there after any rollback, and reverting a template only changes future mail.

1. **Never roll Vercel back past a deployment without `/auth/confirm`** while the hosted templates link to it. Email links expire after one hour (`otp_expiry` = 3600, set the same on hosted projects). Roll back to a build that still has the route, or keep the route in place.
2. **To retire `/auth/confirm`:** first change the hosted templates, then wait at least the email link lifetime (one hour) for outstanding links to expire, and only then deploy the web build without the route.
3. **If a broken deployment already shipped:** redeploy a build that has `/auth/confirm`. Users whose link failed can request a new one: `/forgot-password` for a reset, and the resend button on `/auth/error` or `/check-email` for a confirmation.

### 6. Support Address

The Account page shows `SUPPORT_EMAIL` from `apps/web/src/lib/constants.ts` for account deletion
requests. It is `null` until the owner chooses an address, and must be set before launch. It is public,
so use a product address.
