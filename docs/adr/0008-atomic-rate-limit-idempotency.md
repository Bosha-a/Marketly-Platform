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
- **Known limitation (direct table writes, Research R12)**: Keeping the existing `generations_insert_own` RLS policy means a user inserting directly into `public.generations` via PostgREST bypasses `start_generation`'s limit checks. This cannot trigger paid provider work because `JobRunner` submits jobs only when `POST /api/v1/generations` receives `outcome = 'created'`, and any directly inserted `queued`/`running` rows consume the caller's own concurrency slots until swept by ADR-0007.
- **In-process concurrency slots**: owners can write their own rows' `status` (the update policy and the guard trigger allow `queued|running → failed|canceled`), so the database's active count alone can't bound provider work. `JobRunner` therefore holds a per-user slot (max 3) from just after `start_generation` admits a row until that job's task ends; no client write can release it. If no slot is free, the API cancels the just-admitted row and returns `429 rate_limited.concurrent`. Replays never take a slot. In the short window between a job's terminal write and its task ending (for example, cleanup after a user cancel), a new start can be refused this way and leave a canceled row. Like `JobRunner` itself, the slots are per process (ADR-0011's single-instance limit).
- **Deletes can't reopen the limits**: the `generations_delete_own` policy only lets an owner delete a generation that is finished and older than 60 seconds, so rows still counted by either limit can't be removed to admit more work. Deleting the account (cascade from `auth.users`) is unaffected.
- **Known limitation (owner-written request keys)**: the `generations_update_own` and `generations_insert_own` policies let an owner write `idempotency_key` and `request_hash` on their own rows directly. Doing so can only make a later request of theirs replay the wrong generation of their own, or start a new one that the rate limits still bound; it can't affect another user or exceed the limits.
- **Known limitation (lost admission response)**: if `start_generation` commits but its response is lost before the API submits the job, a retry with the same key replays the `queued` row without running it. The sweeper fails it within 6 minutes (ADR-0007), and the web app uses a new key for each click, so the user can generate again. No provider call is ever duplicated. Recoverable dispatch belongs with the durable queue in ADR-0011's exit criteria.

## Alternatives Considered

- **In-process Python counters / `asyncio.Lock`**: Lost on restart (violates FR-007) and unsafe across multiple instances.
- **Redis token bucket**: Requires new runtime infrastructure (Constitution Article I) and still needs a Postgres check for active running jobs.
- **Revoking `INSERT` on `generations` and making `start_generation` `security definer`**: Unnecessarily widens privileged SQL surface for no provider-cost protection gain.
