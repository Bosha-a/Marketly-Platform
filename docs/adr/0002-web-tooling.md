# ADR-0002: Web Tooling — Configuration Validation (zod) and Unit Testing (Vitest)

- **Status**: Accepted
- **Date**: 2026-12-11
- **Deciders**: Repository owner
- **Related Specs**: `001-repo-ci-environments` (Research R3, R11)

## Context

Feature `001-repo-ci-environments` scaffolds the Next.js web application (14.2.x at the time, 15.5.x since ADR-0004) (`apps/web`) in TypeScript `strict` mode. The web app requires:
- Startup and build-time validation of the three allowed `NEXT_PUBLIC_*` environment variables with clear error messages naming any missing or malformed variable (FR-005).
- A fast unit test runner for TypeScript modules and build/guard scripts (FR-007).

Broader UI stack decisions (styling, component library, form handling, data fetching, and end-to-end browser testing) belong to feature `015-app-shell-onboarding` and are intentionally deferred (decided in [ADR-0014](0014-web-ui-stack.md)).

## Decision

Adopt the following foundational web libraries with exact pins in `apps/web/package.json`:

1. **zod**: Used in `apps/web/src/lib/env.ts` to validate `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`, and `NEXT_PUBLIC_API_URL` at build time and server start, throwing `Invalid environment variable <NAME>: <reason>` on failure.
2. **Vitest** (4.x) with **vite** pinned as a direct dev dependency (Vitest 4 requires the project to provide `vite`): unit testing TypeScript modules in `apps/web` (`vitest run`). Build-guard scripts use Node's built-in test runner.
3. **@supabase/supabase-js**: the official Supabase client (Supabase is mandated by Constitution Article I.3), used by the web app for email/password sign-in against Supabase Auth.

### Amendment 2026-12-11 (pending owner approval)

The dependency audit (FR-012) found high and critical advisories in the originally pinned versions. Within this ADR's decisions:
- zod 3.25 → **4.6.7** (major; the schema uses zod 4's `error` option),
- Vitest 2.1 → **4.1.12**, with vite **7.3.8** added as a direct dev dependency,
- root `pnpm.overrides` move Next.js 14's transitive `glob` to 10.5.0 and `postcss` to 8.5.35 (patched minor versions).
Advisories against `next` 14.x itself are fixed only in Next.js 15.5+, which the constitution does not allow; see research R2.

### Amendment 2026-12-14 (feature `010-post-generation`, owner-approved)

To implement and unit-test the `src/features/generate/` polling hook and UI components before feature `015` mounts the `/generate` route, the following exact versions are pinned in `apps/web/package.json`:

- `@tanstack/react-query`: `5.108.7` (runtime dependency for `useGeneration` polling via `refetchInterval`),
- `@testing-library/react`: `16.3.3`, `@testing-library/jest-dom`: `6.10.0`, `jsdom`: `31.3.0`, and `@vitejs/plugin-react`: `5.2.0` (dev dependencies for Vitest React component/hook tests).

## Consequences

- The schema lives once, in `src/lib/env-schema.mjs` (importable by `next.config.mjs`), with types in `env-schema.d.mts`; `src/lib/env.ts` re-exports it.
- Vitest runs natively with TypeScript and ESM without heavy Jest/Babel configuration.
- Feature `015` will introduce a separate ADR (or extend this record) for UI/component/E2E libraries before adding them.

## Alternatives Considered

- **Hand-written `process.env` checks**: error-prone URL and trailing-slash validation, and requires manual type synchronization.
- **Jest**: slower startup and more brittle ESM/TypeScript configuration compared to Vitest.
