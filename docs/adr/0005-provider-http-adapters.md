# ADR-0005: Raw HTTP Provider Adapters (`httpx`) Without Vendor SDKs

- **Status**: Proposed
- **Date**: 2026-12-12
- **Deciders**: Repository owner
- **Related Specs**: `006-ai-provider-integration`

## Context

Feature 006 integrates Google Gemini and OpenAI for credential verification, caption generation, and image generation. The specification and constitution require exact status-code and response-body mapping (`PRV-R11`), strict control over where user API keys are placed (`PRV-R3`), single-model call isolation with no automatic model fallback (`Article IV.7`, `PRV-AC2`), and an enforceable deadline + retry policy (`FR-005`, `FR-006`).

## Decision

1. Implement provider integrations in `apps/api/app/providers/` directly over `httpx==0.28.1` with a single process-wide `httpx.AsyncClient(follow_redirects=False)` opened and closed in the FastAPI lifespan (`open_http_client()` / `close_http_client()`).
2. Do not add vendor SDK packages (`google-genai`, `openai`, or router layers such as LiteLLM).
3. Use `respx==0.23.1` (dev dependency) to mock Gemini and OpenAI HTTP endpoints deterministically in unit tests.

## Consequences

- **Full error & header control**: Every HTTP status, header (`Retry-After`), body field (`QuotaFailure` violation windows, `retryDelay`, `org_verification_required`, `refusal`), and transport exception maps deterministically to the eight `provider.*` error codes, and the API key never leaves the outbound auth header.
- **No conflicting retry loops**: `call_with_retry` owns every retry and enforces the total wall-clock budget cleanly without hidden vendor-SDK retries.
- **Maintenance**: Endpoint paths and JSON shapes in `gemini.py` and `openai.py` must be kept aligned with provider REST specifications when upgrading API versions or adding providers.

## Alternatives Considered

- **Vendor SDKs (`google-genai`, `openai`)**: Rejected because they bring heavy transitive dependencies, built-in retry/timeout behaviors that conflict with our total-call deadline (`R3`), and SDK exception hierarchies that vary across minor versions.
- **Multi-provider router libraries (LiteLLM, etc.)**: Rejected because implicit fallback across models or providers violates Constitution Article IV.7.
