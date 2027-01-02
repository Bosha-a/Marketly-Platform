# ADR-0010: Auth Signing Mode and Web Session Architecture

- **Status**: Proposed
- **Date**: 2026-12-12
- **Deciders**: Repository owner
- **Related Specs**: `003-account-sign-in` (Research R1, R2, R9, R13)

## Context

Marketly El Posts uses Supabase Auth for email/password authentication (Constitution Article I.3) and requires every protected FastAPI endpoint to validate the caller's Supabase JWT server-side (Article II.2). The web application (`apps/web`, Next.js 15 App Router) and API (`apps/api`, FastAPI) are deployed independently on Vercel and Railway (Article I.5), so the API must verify access tokens locally without a round-trip per request, and the web app must persist and refresh sessions across Server Components, Server Actions, middleware, and browser API requests.

## Decision

1. **Asymmetric JWT verification by default (`jwks`) with `hs256` fallback**:
   - The FastAPI service verifies Supabase access tokens locally against `{SUPABASE_URL}/auth/v1/.well-known/jwks.json` using **ES256** (and **RS256**), caching JWKS keys for 600 s with single-flight forced refreshes throttled to at most once per 30 s when an unknown `kid` arrives.
   - `JWT_MODE=hs256` (using `SUPABASE_JWT_SECRET`) is retained strictly as an explicit configuration fallback for hosted projects that cannot yet use asymmetric signing keys.

   | Environment | Signing Mode (`JWT_MODE`) | Verification Source | Notes |
   | --- | --- | --- | --- |
   | Local (`development`) | `jwks` | Local Supabase Auth JWKS (`ES256`) | Verified against Supabase CLI 3.6.0 |
   | Staging (`staging`) | `jwks` | Hosted Supabase Auth JWKS | Asymmetric keys to be confirmed in Supabase dashboard |
   | Production (`production`) | `jwks` | Hosted Supabase Auth JWKS | Asymmetric keys to be confirmed in Supabase dashboard |

2. **API JWT & HTTP dependencies**:
   - Adopt **`pyjwt[crypto]==2.15.1`** in `apps/api/pyproject.toml` for signature and claim verification (`ES256`/`RS256` via `cryptography`, and `HS256` fallback).
   - Move **`httpx==0.29.0`** from `dev` to runtime `[project].dependencies` for async JWKS fetching (`JwksCache` owned by FastAPI lifespan).

3. **Web SSR session package**:
   - Adopt **`@supabase/ssr` `0.12.7`** alongside `@supabase/supabase-js` `2.120.0` in `apps/web/package.json` for cookie-based session storage (`SameSite=Lax`, `Path=/`, `Secure` outside local HTTP) across Next.js 15 middleware, Server Components, Server Actions, route handlers, and browser requests (`getClaims()` in middleware/server, `Authorization: Bearer` on cross-origin API calls).

## Consequences

- **No token-minting secret in the API**: Under `jwks` mode, the API holds only public verification keys; key rotation in Supabase Auth requires no API redeployment.
- **No per-request Auth network call**: Cached JWKS verification runs locally in-process (< 5 ms target).
- **Accepted v1 cookie trade-off**: Session cookies managed by `@supabase/ssr` are readable by browser JS (not `HttpOnly`) so cross-origin API requests can send `Authorization: Bearer` without credentialed CORS; mitigated by React escaping, no third-party scripts in v1, 15-minute access-token TTL, and refresh-token rotation.
- **Stateless access-token lifetime**: After sign-out (`scope: "local"`), an already-issued access token remains valid at the API until `exp` (at most 15 minutes, `jwt_expiry` = 900). The same applies to other devices after a password change.
- **Email links need a button press (2027-01-02)**: opening `/auth/confirm` uses nothing. Confirming an email doesn't sign the browser in, and a password reset ends its session, so a link from someone else can't leave a visitor in that person's account.
- **Passwords**: at least 10 characters with a letter and a number. Changing one needs the current password, except through a reset link.
- **Two-step sign-in is not in v1**: it needs recovery codes and a support address first, or users could be locked out.

## Alternatives Considered

- **`HS256` everywhere**: Simpler setup, but leaks of `SUPABASE_JWT_SECRET` from API configuration would allow forging tokens for any user.
- **Calling `GET /auth/v1/user` on every API request**: Adds a network round trip and makes every API call fail during brief Auth outages.
- **`python-jose` or `authlib`/`joserfc`**: `python-jose` has historical algorithm-confusion issues and minimal maintenance; `authlib`/`joserfc` add unnecessary OAuth complexity.
- **Next.js BFF proxy with `HttpOnly` cookies**: Adds latency and couples frontend and backend trust boundaries contrary to independent deployment.
