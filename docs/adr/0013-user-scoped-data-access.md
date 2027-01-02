# ADR-0013: User-Scoped Data Access and Confined Service-Role Privileges

- **Status**: Proposed
- **Date**: 2026-12-12
- **Deciders**: Repository owner
- **Related Specs**: `004-tenant-data-isolation` (Research R9, R10; AU-R12, AU-R13)

> **Numbering note**: Planned as ADR-0004 in `docs/implementation-plan.md`, renumbered to ADR-0013 because `docs/adr/0004-nextjs-15-upgrade.md` holds the Next.js 15 decision.

## Context

Constitution Articles II.4, II.7, III.3, and III.5 require multi-tenant isolation to be enforced by **both** backend authorization checks and PostgreSQL Row Level Security (RLS), and require privileged service-role / direct database access to be strictly confined to three explicitly authorized modules. Feature `004-tenant-data-isolation` implements the database tables, RLS policies, and the API data-access boundary.

## Decision

1. **Per-request user-scoped PostgREST and Storage clients (`postgrest==2.34.1`, `storage3==2.34.1`)**:
   - Adopt **`postgrest==2.34.1`** and **`storage3==2.34.1`** in `apps/api/pyproject.toml`: only the two clients the API uses, not the `supabase` meta-package, which would also install `realtime` (with `websockets`), `supabase-auth` and `supabase-functions`. `httpx` moves from `0.29.0` to `0.28.1` because both clients require `httpx>=0.26,<0.29`.
   - `app/db/user_db.py` (`UserDb`) wraps `postgrest.AsyncPostgrestClient` (`{SUPABASE_URL}/rest/v1`) and `storage3.AsyncStorageClient` (`{SUPABASE_URL}/storage/v1`) configured with the caller's verified `Authorization: Bearer <access_token>` and `apikey: <publishable key>`.
   - FastAPI's `get_user_db` dependency creates and closes a `UserDb` per request so every user-scoped query and Storage operation executes under PostgreSQL RLS as `authenticated` (`auth.uid()`). Background jobs started within a token's lifetime use `user_db_for(user_id, access_token, settings)`.

2. **Confined privileged access (`asyncpg` + service-role Storage)**:
   - `app/security/service_role.py` is the only module permitted to read `settings.supabase_service_role_key` or `settings.database_url`.
   - Direct `asyncpg` pools on `DATABASE_URL` (added in feature `005-provider-key-management` for `private.*` Vault functions) and privileged `storage3.AsyncStorageClient` (`get_service_client` for signed URLs and API-only `brand-assets` writes/deletes) are restricted by the **three-module rule** (`ALLOWED_IMPORTERS`):
     1. `app.services.credentials` (Vault key storage and verification)
     2. `app.storage.signing` (short-lived signed URL generation for logos and images, plus API-only `brand-assets` uploads and deletions after `UserDb` RLS verifies kit ownership)
     3. `app.scripts.delete_account` (operator-run account deletion)
   - An AST and static scan (`tests/unit/test_service_role_guard.py`) enforces this confinement in CI.

## Consequences

- **Defense in depth**: Even if a service omits a `.eq("user_id", ...)` filter, PostgreSQL RLS refuses cross-tenant reads, writes, and Storage access.
- **API-only writes on `brand-assets` (`009-brand-logo-assets` amendment)**: Migration `20261212003000_brand_assets_api_only_writes.sql` narrows `storage.objects` `INSERT`, `UPDATE`, and `DELETE` policies for `authenticated` to `generated-images` only. Browsers retain owner-prefixed `SELECT` access via signed links (`storage_objects_select_own`), while all `brand-assets` writes and deletions flow through `app.storage.signing` after `UserDb` confirms kit ownership and the API sanitizes uploads (`FR-002`).
- **Direct writes are limited (amended 2027-01-02, `20270102000000_abuse_limits.sql`)**: a signed-in user can still call PostgREST and Storage with their own token, but can't create data around the API:
  - `generations` rows come only from `start_generation`, and `content_items` rows only from `finish_generation`. Guard triggers check a transaction-local flag that clients can't set.
  - `generated-images` accepts one file, at `{user_id}/{generation_id}/{content_id}.png`, while that generation is running, up to 1 GB per user. Nobody can overwrite one.
  - Every JSON and text column a client can write has a size limit.
- **Remaining trade-off**: owners can still change their own rows within those limits (for example, set their generation's `status`), and can call `start_generation` and `finish_generation` themselves, at the same rate limits as the API. So a generated image file isn't proof that the API made it. Isolation between users is unaffected.
- **Per-request overhead is minimal**: Constructing lightweight `AsyncPostgrestClient` / `AsyncStorageClient` wrappers avoids initializing full `supabase.AsyncClient` auth/realtime state per request.
- **Explicit boundary for privileged paths**: Any future module attempting to bypass RLS via service-role keys or `DATABASE_URL` fails unit tests (`test_service_role_guard.py`) unless explicitly approved via spec amendment and `owner-signoff`.

## Alternatives Considered

- **Single `asyncpg` pool setting `set local role authenticated` and `request.jwt.claims`**: Faster per query, but duplicates PostgREST's JWT claim/role plumbing and risks running privileged if session state resets improperly.
- **Using a service-role Supabase client everywhere with API-side `.eq("user_id", ...)` filters**: Violates Constitution Article III.3 by reducing isolation to a single application-layer barrier.
- **`import-linter` dependency**: Adds another tool for a single rule when a small AST + string guard test (`test_service_role_guard.py`) already covers imports, secret keys, and SQL bypass literals.
