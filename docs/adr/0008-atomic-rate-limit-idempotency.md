# ADR-0008: Atomic Per-User Rate Limits and Idempotency Gate

- **Status**: Proposed
- **Date**: 2026-12-14
- **Deciders**: Repository owner
- **Related Specs**: `012-generation-safeguards` (Research R1–R6, R12, FR-001 to FR-004, FR-007)

## Context

`POST /api/v1/generations` (and later `POST /api/v1/content/{id}/regenerate` in feature `014`) must prevent double-click/retry duplicates within 24 hours, reject reused `Idempotency-Key` values with a different request body (`409 idempotency.key_reused`), and enforce per-user limits of 10 starts per 60 seconds and 3 concurrent `queued`/`running` jobs atomically across concurrent requests and service restarts — without adding Redis or a separate coordination service (Constitution Article I).

## Decision

1. **Single atomic Postgres gate (`public.start_generation`)**:
   - Defined as `security invoker` with `set search_path = ''`, granted to `authenticated` only, and invoked via PostgREST `rpc('start_generation', ...)` using the caller's verified JWT so RLS applies to every read and write.
   - Takes a per-user transaction-scoped advisory lock `pg_advisory_xact_lock(hashtextextended('start_generation:' || auth.uid()::text, 0))` so concurrent requests for the same user serialize without blocking other users.
   - Inside that transaction, executes in order:
     1. **Idempotency lookup (when `p_idempotency_key` is non-null)**:
        - Row younger than 24 h with matching `request_hash` → returns `{"outcome": "replayed", "generation": <row>}` (no new row, no job submitted).
        - Row younger than 24 h with different `request_hash` → returns `{"outcome": "key_reused"}` (`409`).
        - Row older than 24 h → clears `idempotency_key = null` on the expired row (retaining its `request_hash`) so the key can be reused while keeping the unique index `(user_id, idempotency_key)` valid.
     2. **Per-minute limit**: counts caller rows with `created_at > now() - interval '60 seconds'`; at `>= 10`, returns `{"outcome": "rate_limited.per_minute", "retry_after_s": clamp(ceil(60 - age_of_oldest), 1, 60)}` (`429`).
     3. **Concurrent limit**: counts caller rows with `status in ('queued', 'running')`; at `>= 3`, returns `{"outcome": "rate_limited.concurrent", "retry_after_s": 10}` (`429`).
     4. **Insert**: inserts the `queued` row forcing server-controlled fields (`user_id = auth.uid()`, `status = 'queued'`, `stage = null`, `idempotency_key`, `request_hash`) and ignoring any protected fields in `p_row`, returning `{"outcome": "created", "generation": <row>}`.
2. **Canonical request fingerprint (`app/generation/idempotency.py`)**:
   - `request_hash_for(scope, body)` computes the lowercase 64-char hex SHA-256 of `<scope>\n<canonical JSON>` (`model_dump(mode="json")` serialized with `sort_keys=True, separators=(",", ":"), ensure_ascii=False`), enforced by table constraints `generations_request_hash_format` and `generations_key_has_hash`.
   - Feature `010` uses `GENERATION_CREATE_SCOPE = "generations.create.v1"`; feature `014` is bound to use `"content.regenerate.v1:<content_id>"`.
3. **Early read-only replay lookup (`GenerationService.start`)**:
   - Before token-lifetime, model-catalog, Brand Kit, and credential checks, `find_by_key(idem_key)` checks the 24 h window so valid replays succeed even if the kit or credential was later deleted or the user is currently at a rate limit. A job is submitted to `JobRunner` only when `start_generation` returns `created`.

## Consequences

- **Atomic and restart-safe with zero new infrastructure**: All rate-limit and idempotency state lives in Postgres alongside `generations`.
- **In-process concurrency slots**: owners can write their own rows' `status` (the update policy and the guard trigger allow `queued|running → failed|canceled`), so the database's active count alone can't bound provider work. `JobRunner` holds a per-user slot (max 3) from just before admission until that job's task ends; no client write can release it. The API passes `p_slot_available` to `start_generation`, which still replays a matching key but refuses to insert without a slot. A slot refusal therefore leaves no row behind and the key stays free to retry. Replays never keep a slot. While more than three requests from one user are being admitted at once, the extra ones can get a retryable `429`. Like `JobRunner` itself, the slots are per process (ADR-0011's single-instance limit).
- **Deletes can't reopen the limits or the replay window**: the `generations_delete_own` policy only lets an owner delete a generation that is finished, older than 60 seconds, and, if it has a request key, older than 24 hours. Rows still counted by either limit, and replay records inside their window, can't be removed. Deleting the account (cascade from `auth.users`) is unaffected.
- **Only `start_generation` writes the request binding**: the `generations_guard_request_key` trigger refuses any client (`authenticated`, `anon`) insert that sets `idempotency_key` or `request_hash`, and any client update that changes them. `start_generation` sets a transaction-local flag around its own two writes (the insert and the 24 h key release). Clients can't set that flag: a direct PostgREST write is one statement in its own transaction, and `pg_catalog.set_config` isn't exposed. Trusted roles (`postgres`, `service_role`) aren't restricted.
- **Admitted but undispatched rows are run on retry**: the API claims a new row's id in `JobRunner` before admission and keeps the claim until the task ends. When a same-key retry finds a `queued` row that this process hasn't claimed, it runs that row once, after the usual token, model, kit and credential checks. Such a row comes from a lost admission response, a restart before the job started, or a direct `start_generation` call. A `queued` row has made no provider call yet, so this never duplicates provider work. `running` rows are never re-dispatched.
- **Upgrade remediation**: the migration locks `generations` against writes, clears key and fingerprint values that the new checks would reject (rows that owners wrote before this migration), and only then adds the checks. One bad row can't block the upgrade, and no new one can be written between the clean-up and the validation.
- **Operational constraint (no version overlap or API-only rollback)**: the pre-012 API ignores the request binding and both limits. Traffic must never be served by the pre-012 API once this migration is applied: deploy the database migration and the API together without an overlap window (v1 runs one Railway instance; use a stop-then-start deploy). Don't roll back the API alone. To back out, first stop new generations, then roll back. Provider work already started by an old API can't be recalled.
- **Direct table writes are closed (2027-01-02 security audit)**: the guard trigger now refuses every client insert into `generations` outside `start_generation`, so its limits can no longer be bypassed (previously a known limitation, Research R12).
- **Key checks**: `private.admit_credential_check` allows 10 key checks a minute per user, counted in `private.credential_checks`.

## Alternatives Considered

- **In-process Python counters / `asyncio.Lock`**: Lost on restart (violates FR-007) and unsafe across multiple instances.
- **Redis token bucket**: Requires new runtime infrastructure (Constitution Article I) and still needs a Postgres check for active running jobs.
- **Revoking `INSERT` on `generations` and making `start_generation` `security definer`**: Unnecessarily widens privileged SQL surface for no provider-cost protection gain.
