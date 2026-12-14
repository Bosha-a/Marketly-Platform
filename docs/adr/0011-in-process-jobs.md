# ADR-0011: In-Process Generation Job Runner

- **Status**: Proposed
- **Date**: 2026-12-13
- **Deciders**: Repository owner
- **Related Specs**: `010-post-generation` (Research R1–R2, FR-009, FR-012), `012-generation-safeguards` (ADR-0007)

## Context

Social post generation runs two sequential AI provider calls (caption up to 60 s and image up to 150 s) plus image normalization and storage upload, so `POST /api/v1/generations` must return `202 Accepted` immediately while work executes in the background. Constitution Article I mandates FastAPI and Supabase without adding unapproved runtime infrastructure, while Article VII.8 requires any temporary architectural workaround to be documented and tracked.

## Decision

1. **In-process `JobRunner` in the FastAPI lifespan**:
   - `app/generation/runner.py` defines `JobRunner`, instantiated during FastAPI lifespan startup (`app.state.job_runner`) and shut down cleanly on exit (`await job_runner.shutdown(10.0)` before closing the shared provider HTTP client).
   - `JobRunner.submit(generation_id, coro)` wraps the coroutine in an `asyncio.Task`, holds a strong reference keyed by `generation_id` until completion so tasks are never garbage-collected mid-flight, and logs unhandled exceptions through the redacting logger without crashing the process.
   - `JobRunner.cancel(generation_id)` cancels only the matching in-process task when called from `POST /api/v1/generations/{generation_id}/cancel`.
2. **State exclusively in Postgres (`generations` and `content_items`)**:
   - All job status, stage, error, cancellation flag, and timestamps live in `public.generations`; the in-process task holds no durable state.
   - A `before update` trigger (`generations_guard_transition`) and conditional SQL functions (`public.finish_generation`, `public.cancel_generation`) make Postgres the single source of truth for terminal transitions.
3. **User-JWT writes with the 360 s token-lifetime rule**:
   - Each job writes to PostgREST and Storage (`generated-images`) via `user_db_for(user_id, access_token, settings)` using the caller's own verified Supabase JWT so PostgreSQL RLS applies to every row and object write (keeping `app.security.service_role` confined to its three allowed modules).
   - `POST /api/v1/generations` checks that the caller's token has at least **360 seconds** remaining before expiry (covering the 5-minute polling ceiling plus margin) and rejects shorter-lived tokens with `401 auth.token_expired` so the web client refreshes and retries once.
4. **Single-instance limit and exit criteria**:
   - v1 runs a single FastAPI instance on Railway. A process restart loses any in-flight tasks; feature `012-generation-safeguards` delivers the `pg_cron` sweeper (`private.sweep_interrupted_generations()`, recorded in [ADR-0007](0007-generation-sweeper.md)) that marks orphaned `queued`/`running` rows as `failed` (`generation.interrupted`) within 6 minutes, while the web client stops polling after 5 minutes.
   - **Exit criteria**: Replace `JobRunner` with an external durable queue and dedicated worker service (e.g., Redis + arq/RQ/Celery) as soon as the API scales beyond a single instance or sustained concurrent generation queue depth requires cross-process scheduling and restart recovery.

## Consequences

- **Simplicity and zero new infrastructure**: No Redis broker, separate worker deployment, or split provider-adapter surface is required for v1.
- **RLS preserved on background writes**: Using `user_db_for` avoids expanding service-role database access.
- **Accepted trade-off (restart interruption & single-instance coupling)**: Running tasks cannot survive a server restart or be canceled from a different API instance; tracked by feature `012` (sweeper) and the exit criteria above.

## Alternatives Considered

- **FastAPI `BackgroundTasks`**: Runs after the HTTP response, but provides no handle to cancel an in-flight task by `generation_id` and no graceful shutdown timeout.
- **Dedicated worker + Redis queue (arq/Celery/RQ)**: Correct long-term architecture for multi-instance deployments, but adds operational complexity, a new runtime dependency, and a second deployment before v1 needs horizontal scaling.
- **Supabase Edge Functions**: Would split provider adapter logic, retry policies, and Pillow image processing out of `apps/api/app/providers/` and `app/images/`, violating Constitution Article IV.4.
