# Runbook: AI Provider Errors and Adding a Provider

Feature `006-ai-provider-integration` normalizes all Google Gemini and OpenAI failures into eight typed error codes behind `ProviderAdapter` (`apps/api/app/providers/`).

## Provider Error Codes

| Code | HTTP status (sync) | Retries | User-facing message |
|---|---|---|---|
| `provider.invalid_credentials` | `409` | `0` | Your provider rejected this API key. Check or replace it in Settings → API keys. |
| `provider.quota_exceeded` | `409` | `0` | Your provider account has run out of quota or credit. Check billing with your provider. |
| `provider.rate_limited` | `502` | `2` | Your provider is limiting requests right now. Try again in a moment. |
| `provider.content_blocked` | `409` | `0` | Your provider's safety filter blocked this request. Try rewording the brief. |
| `provider.model_unavailable` | `502` | `0` | This model isn't available on your provider account. |
| `provider.timeout` | `502` | `2` (inside call deadline) | Your provider took too long to respond. Try again. |
| `provider.unavailable` | `502` | `2` | Your provider is unavailable right now. Try again later. |
| `provider.bad_response` | `502` | `1` | Your provider returned a response we couldn't use. Try again. |

## Quota vs Rate Limit

- **OpenAI:** a 429 with `insufficient_quota` is `provider.quota_exceeded` (spent credit, no retry). Any other 429 is `provider.rate_limited`, retried after `Retry-After`.
- **Gemini:** every 429 carries a `QuotaFailure` detail, per-minute limits included. The adapter looks at the violation's `quotaId`/`quotaMetric`:
  - `PerDay` or `PerMonth`: `provider.quota_exceeded`, no retry;
  - anything else, including `PerMinute` and a bare `QuotaFailure`: `provider.rate_limited`, retried after `retryDelay`.

## OpenAI Organization Verification

- When OpenAI returns `403` indicating the organization must be verified for the requested model, `OpenAIAdapter` emits `ProviderError(code="provider.model_unavailable", detail_code="org_verification_required")`.
- `error_body(err)` and `to_api_error(err)` both return:
  - `message`: `"OpenAI needs your organization to be verified before this model can be used. Verify it in your OpenAI settings, then try again."`
  - `details`: `{"settings_url": "https://platform.openai.com/settings/organization/general"}`

## Reading Redacted Logs

- User keys are registered via `app.logging.register_secret()` at the entry of every adapter method.
- `ProviderError.detail` stores only redacted provider text truncated to 300 characters (`redact(detail)[:300]`) and is **never** sent in API responses or saved to `generations.error`.
- `call_with_retry()` logs only `provider_retry code=<code> attempt=<n>` (`WARNING`) and never logs keys, headers, or provider bodies.
- `CredentialsService` logs only `credential_verification_failed provider=<provider> code=<code>` (`WARNING`).
- Every adapter raises mapped `ProviderError` instances outside exception handlers so `__cause__` and `__context__` never hold `httpx.Request` or `httpx.Response` references.
- **Generation job errors & log lookup (`010-post-generation`)**:
  - When a background job fails (`failed` or `partially_succeeded`), `run_generation()` (`apps/api/app/generation/runner.py`) stores `error_body(err)` (`{code, message, details}` built from `PROVIDER_MESSAGES`, never raw provider text) in `public.generations.error` via `public.finish_generation`. `GET /api/v1/generations/{generation_id}` populates `ErrorBody.request_id` at read time.
  - Background task failures in `JobRunner` log `generation_job_failed generation_id=<uuid>` through the redacting logger; search logs by `generation_id=<uuid>` to correlate a user-reported failure with its job trace.

## Adding a New Provider Checklist (`FR-002`)

Adding a provider requires zero changes to the generation flow. Complete every item below:

1. **Adapter module**: Add `apps/api/app/providers/<provider>.py` implementing `ProviderAdapter` (`verify_credentials`, `generate_caption`, `generate_image`) over the shared `httpx.AsyncClient`.
2. **Registry**: Add the `<provider>` branch in `get_adapter()` in `apps/api/app/providers/__init__.py`.
3. **API enum**: Add the enum member to `Provider` in `apps/api/app/schemas/credentials.py`.
4. **Key format validation**: Add the prefix regex and non-echoing format error message in `apps/api/app/services/credentials/formats.py`.
5. **Database migration + tests**: Add a new forward-only migration updating the `provider` `CHECK` constraints in `public.provider_credentials`, `public.generations`, and `public.content_items` plus `private.*` Vault functions (`store_provider_key`, `read_provider_key`, `delete_provider_key`, `set_credential_status`), paired with pgTAP assertions.
6. **Model catalog**: Add supported text/image models to the model catalog (Feature `007`).
