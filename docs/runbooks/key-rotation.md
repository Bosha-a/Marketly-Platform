# Runbook: Provider API Key Storage, Rotation, and Account Deletion

User-supplied OpenAI and Google Gemini API keys (`BYOK`, Article IV.1) are encrypted at rest in Supabase Vault and managed exclusively through `private.*` `SECURITY DEFINER` PostgreSQL functions and `app.services.credentials`.

## How Vault Stores Keys

- Each key is stored as one secret in `vault.secrets` named `provider_key:{user_id}:{provider}`.
- `public.provider_credentials` stores only non-secret metadata: `vault_secret_id`, `key_hint` (`"…" + last 4 chars`), `status` (`unverified | valid | invalid`), `last_verified_at`, and `last_error_code`.
- Only `service_role` (never `public`, `anon`, or `authenticated`) has `USAGE` on `private` and `EXECUTE` on the five `private` credential functions (`store_provider_key`, `read_provider_key`, `delete_provider_key`, `set_credential_status`, `list_credentials`).

## Rotation (Replacing a Key)

- Saving a new key (`PUT /api/v1/credentials/{provider}` or `private.store_provider_key`) acquires a transaction-scoped advisory lock (`provider_key:{user_id}:{provider}`), updates the existing secret in place via `vault.update_secret`, keeps `vault_secret_id` unchanged, resets `status = 'unverified'` (`last_verified_at = null`, `last_error_code = null`), and immediately re-verifies the new key.
- Every save stamps a new random `key_revision`. Verification results (and the job hook `mark_invalid`) are written only for the revision that was checked, so a slow check of an old key can never change a replacement's status.
- The API reaches the database over verified TLS (`DATABASE_SSL_ROOT_CERT`) whenever `DATABASE_URL` is not local.
- Because secrets are updated in place under the advisory lock, there is at most one `vault.secrets` row per `(user_id, provider)`.
- Deleting a key (`DELETE /api/v1/credentials/{provider}`) removes the `public.provider_credentials` row; the `after delete` trigger `private.on_credential_deleted()` automatically deletes the backing `vault.secrets` row.

## Before Feature 006 (Provider Adapters)

- With `FAKE_PROVIDERS=false` (staging, production), verification has no real adapter yet. Saving still stores the key, but the API answers 502 `provider.unavailable` ("Your key was saved, but we couldn't reach the provider") and the key stays `unverified`. Listing and removing keys work normally.
- This is expected until feature 006 merges; it is not a Vault or database fault.

## Account Deletion Cascade

- Deleting a user from `auth.users` cascades (`on delete cascade`) to `public.provider_credentials`.
- Every deleted `public.provider_credentials` row fires `private.on_credential_deleted()`, deleting its `vault.secrets` row atomically in the same transaction so zero secrets are left orphaned.

## Verification Integration

- `app.services.credentials.verifier.get_verifier()` delegates verification to Feature 006's `get_adapter(provider).verify_credentials(key, timeout_s=settings.verify_timeout_s)` (`FakeAdapter` when `FAKE_PROVIDERS=true`, or `GeminiAdapter` / `OpenAIAdapter` otherwise) and converts `ProviderError` into `VerificationFailed(err.code)`.

## What Support Must Never Do

- **Never** read, export, decrypt, log, or ask users to share raw API keys in support tickets, chats, or diagnostics.
- **Never** call `private.read_provider_key(...)` or query `vault.decrypted_secrets` manually against staging or production databases for debugging or support investigations.
- If a user suspects compromise or verification failure, instruct them to revoke the key in their OpenAI or Google AI Studio dashboard and either delete or replace it under **Settings → API keys**.
