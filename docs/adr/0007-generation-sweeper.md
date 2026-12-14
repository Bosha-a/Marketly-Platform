# ADR-0007: Interrupted-Generation Sweeper via pg_cron

- **Status**: Proposed
- **Date**: 2026-12-14
- **Deciders**: Repository owner
- **Related Specs**: `012-generation-safeguards` (Research R7–R8, FR-005, SC-003), `010-post-generation` (ADR-0011)

## Context

In-process background generation jobs (`JobRunner`, ADR-0011) do not survive an API process restart or deploy. Without a recovery mechanism, any generation that was `queued` or `running` when the API stopped would stay non-terminal indefinitely, leaving users with a spinner (until the web 5-minute polling timeout) and permanently consuming their 3-concurrent-job limit. Constitution Article II.7 forbids expanding the service-role surface inside the API, and FR-005 requires recovery to run at least once per minute independently of web traffic.

## Decision

1. **Extension (`pg_cron`)**:
   - Enable Supabase's built-in `pg_cron` extension (`create extension if not exists pg_cron;`, version `1.6.4` in the local and hosted Supabase Postgres 17 image).
   - Schedule one recurring job named `sweep-interrupted-generations` on `* * * * *` (every minute) executing `select private.sweep_interrupted_generations()`.
2. **Sweeper function (`private.sweep_interrupted_generations()`)**:
   - Defined in the unexposed `private` schema as `security definer`, owned by `postgres`, with `set search_path = ''`, and `EXECUTE` revoked from `public`, `anon`, and `authenticated`.
   - Updates `public.generations` rows where `status in ('queued', 'running')` and `coalesce(started_at, created_at) < now() - interval '5 minutes'`, setting `status = 'failed'`, `stage = null`, `finished_at = now()`, and `error = {"code": "generation.interrupted", "message": "This generation was interrupted. Please try again.", "details": {}}`.
   - Uses the partial index `generations_active_user_idx` on `(user_id, created_at) where status in ('queued', 'running')`.
   - Returns the integer count of transitioned rows.
3. **Live-job boundary (Research R8)**:
   - Provider calls are bounded to 60 s (caption) and 150 s (image), well inside the 5-minute threshold. If an active job ever did overrun 5 minutes, `finish_generation` returns `false` on the already-failed row and the runner deletes any newly uploaded image without writing a dangling content item.

## Consequences

- **Zero API traffic dependency & zero new service-role code**: Recovery runs inside Postgres every 60 s even if the API is temporarily down or restarting; worst-case time to `failed` is 5 minutes + 1 minute cron interval (< 6 minutes, SC-003).
- **Guard-trigger compatibility**: Uses the existing `queued|running → failed` transition permitted by `generations_guard_transition`.
- **Rollback**: Run `select cron.unschedule('sweep-interrupted-generations');` to stop scheduled sweeps immediately without reverting any schema columns or constraints.

## Alternatives Considered

- **Startup sweep inside FastAPI lifespan**: Misses crashes without an immediate restart and breaks once multiple API instances exist.
- **Background loop inside FastAPI**: Stops when the API is down and would require adding a new service-role database writer (violating Constitution Article II.7).
- **Scheduled Supabase Edge Function**: Adds a separate runtime deployment and requires service-role credentials.
