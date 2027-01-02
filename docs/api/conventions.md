# Contract: Shared API Conventions (v1)

Applies to every endpoint of the Marketly El Posts API. Shapes are defined in
[../data-model.md](../data-model.md); decisions and rationale in [../research.md](../research.md).

## Transport

- Base path: `/api/v1` (FR-003). Nothing is served outside it, including the docs:
  `/api/v1/docs` and `/api/v1/openapi.json`, enabled in development only (FR-001, narrowed by the 2027-01-02 security audit).
- Bodies: `application/json; charset=utf-8`, except logo upload (`multipart/form-data`, feature 009).
  JSON properties and query parameters are snake_case; IDs are UUIDs; timestamps are ISO-8601 UTC
  with `Z` (FR-004).
- Authentication: `Authorization: Bearer <Supabase access token>` on every route except
  `GET /api/v1/health` and `GET /api/v1/health/ready` (enforced by feature 003).

## Authentication (Feature 003)

- **Transport**: Send `Authorization: Bearer <access_token>` (case-insensitive scheme). Tokens are never read from cookies, query strings, or bodies. OpenAPI declares the `HTTPBearer` security scheme on every protected route.
- **Public routes**: Only `GET /api/v1/health` and `GET /api/v1/health/ready` accept unauthenticated requests. All other `/api/v1` operations require a valid Supabase JWT.
- **Identity**: `CurrentUser.id` comes exclusively from verified `sub`; any user ID in path, query, or body is ignored for authorization.
- **401 failures**: Every auth failure returns `401` with `ErrorEnvelope`, `details: {}`, and `WWW-Authenticate: Bearer`:
  - `auth.missing_token` — `"Sign in to continue."` (missing or empty bearer header)
  - `auth.invalid_token` — `"Your session is not valid. Sign in again."` (bad signature, scheme, `alg`/`kid`, `aud`, `iss`, `sub`, `role`, or `is_anonymous`)
  - `auth.token_expired` — `"Your session has expired. Sign in again."` (valid signature, `exp` passed with zero leeway)
- **Ordering note**: FastAPI parses JSON bodies before running dependencies, so an unauthenticated request with malformed JSON receives `400 request.malformed`; any well-formed unauthenticated request receives `401`.
- **Known limitation**: Because API verification is stateless, an already-issued access token remains valid until its `exp` (at most 1 hour) even after sign-out; revoking tokens of deleted accounts belongs to feature 018.

## Data access and ownership (Feature 004)

- **User-scoped access**: Route handlers and services must access Postgres and Storage exclusively through `get_user_db` (`UserDb`), filtering explicitly by `CurrentUser.id` in application queries as the first barrier alongside Postgres RLS as the second barrier.
- **Opaque missing/foreign resources**: Single-resource reads, updates, and deletes must raise `not_found()` (`404`) when a row does not exist or belongs to another user, never `403`.
- **Privileged access confinement**: Only `app.services.credentials`, `app.storage.signing`, and `app.scripts.delete_account` may import `app.security.service_role`. The service-role key and `database_url` may be referenced only in `app/config.py` and `app/security/` (enforced by `tests/unit/test_service_role_guard.py`).
- **Isolation matrix**: Every ID-addressed endpoint in `packages/api-client/openapi.json` (except `{provider}` routes) is called by user B with user A's IDs in `tests/integration/test_isolation_matrix.py` (`@pytest.mark.security`), and A's rows and files must be unchanged afterwards. Cross-tenant references inside request bodies are refused by the database's composite foreign keys (`supabase/tests/012_cross_ref.test.sql`). Endpoints whose contract still declares `501` pass while unimplemented (`501` returned for both A and B), and any endpoint declaring `200`/`204`/`404` MUST enforce full isolation or the matrix fails.

## Headers

| Header | Direction | Rule |
| --- | --- | --- |
| `X-Request-ID` | request | Optional. Echoed only if a canonical UUID; otherwise replaced. |
| `X-Request-ID` | response | Always present (FR-005, SC-002). Equals `error.request_id` on errors. |
| `Idempotency-Key` | request | Only on `POST /generations` and `POST /content/{content_id}/regenerate`. 8–128 of `[A-Za-z0-9_-]` (FR-011). |
| `Retry-After` | response | On every 429, in whole seconds. |

## CORS (FR-012)

- `Access-Control-Allow-Origin` is sent only for an origin listed exactly in the environment's
  `CORS_ORIGINS`. Any other origin gets no CORS grant headers.
- Allowed methods: `GET, POST, PUT, PATCH, DELETE`. Allowed request headers: `Authorization,
  Content-Type, Idempotency-Key, X-Request-ID`. Exposed: `X-Request-ID, Retry-After`.
  Credentials (cookies): not allowed. Preflight cache: 600 s.

## Errors (FR-006–FR-009)

Every non-2xx body:

```json
{
  "error": {
    "code": "validation.failed",
    "message": "Some fields are invalid.",
    "details": { "fields": { "name": "Must be 1 to 60 characters." } },
    "request_id": "6f1c1a8e-3f0e-4c38-9a0e-2a8f4b1d9c11"
  }
}
```

Rules:
- `message` and `details` never contain secrets, tokens, raw provider responses, submitted values
  of invalid fields, exception text or stack traces.
- A resource that does not exist **or belongs to another user** returns 404 `<resource>.not_found`.
  No endpoint ever returns or declares 403 (FR-008).

### Status code catalog

| Status | Meaning | Code(s) defined here | Notes |
| --- | --- | --- | --- |
| 400 | Malformed request | `request.malformed`, `pagination.invalid_cursor` | Unparseable JSON, wrong body type, bad cursor |
| 401 | Unauthenticated | `auth.missing_token`, `auth.invalid_token`, `auth.token_expired` | Issued by feature 003 |
| 404 | Not found or not owned | `route.not_found`, `<resource>.not_found` | Resources: `brand_kit`, `logo`, `generation`, `content`, `credentials` |
| 405 | Method not allowed | `method.not_allowed` | Framework-level only |
| 409 | Conflict | `idempotency.key_reused` | Features add their own (`credentials.missing`, `generation.not_cancelable`, ...) |
| 413 | Payload too large | `request.too_large` | Every body over 512 KB, before sign-in is checked. Features may add specific codes (`asset.too_large`: logo uploads over 6 MB) |
| 415 | Unsupported media type | `request.unsupported_media_type` | |
| 422 | Validation failed | `validation.failed` | `details.fields` required |
| 429 | Rate limited | `rate_limited.per_minute`, `rate_limited.concurrent` | `Retry-After` required; limits in feature 012 |
| 500 | Unexpected failure | `internal.error` | Fixed message; nothing from the exception |
| 501 | Not implemented (stub) | `not_implemented` | Temporary: only until the owning feature ships |
| 502 | Provider error | `provider.<reason>` | Codes owned by feature 006 |
| 503 | Dependency unavailable | `dependency.<name>_unavailable` | e.g. `dependency.database_unavailable` |

Adding a code: add a row (or code) here in the owning feature's PR and record it in
`docs/api-changelog.md`. Codes are never renamed or reused for a different meaning.

## Pagination (FR-010)

- Paginated lists: `GET /api/v1/brand-kits`, `GET /api/v1/content`, and any later list of
  user-created resources.
- Request: `?limit=1..50` (default 20), `?cursor=<opaque>`.
- Response: `{"items": [...], "next_cursor": "<opaque>" | null}`.
- Fixed collections (`GET /credentials`, `GET /models`) are not paginated.

## Versioning (FR-003)

- Breaking changes go to a new prefix (`/api/v2`) or are recorded as `breaking` in
  `docs/api-changelog.md` before merge.
- CI: a PR that changes `packages/api-client/openapi.json` without changing
  `docs/api-changelog.md` fails the `contract-drift` job.
