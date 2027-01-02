# ADR-0009: Deterministic Simulated Providers (`FAKE_PROVIDERS`)

- **Status**: Proposed
- **Date**: 2026-12-12
- **Deciders**: Repository owner
- **Related Specs**: `006-ai-provider-integration`, `005-provider-key-management`, `002-api-contract-conventions`

## Context

Automated integration, security-leakage, and end-to-end tests need deterministic AI provider verification, caption generation, and image generation without making outbound calls or requiring real vendor API keys (`Constitution Article VIII`, `FR-008`). At the same time, enabling simulated AI responses outside development must be impossible.

## Decision

1. `Settings.fake_providers` (`FAKE_PROVIDERS`, boolean, default `false`) selects `FakeAdapter(provider)` inside `app.providers.get_adapter(provider)` instead of `GeminiAdapter` or `OpenAIAdapter`.
2. `Settings._validate_cross_field_rules` rejects startup when `FAKE_PROVIDERS=true` and `ENVIRONMENT` is not `development` (`test_fake_providers_rejected_outside_development`). Amended 2027-01-02: staging was allowed before the security audit.
3. `FakeAdapter` routes behavior solely by key prefix (`fake-invalid*`, `fake-quota*`, `fake-slow*`, `fake-image-fails*`, and default success returning a valid caption and a `zlib`-built 1024×1024 PNG).

## Consequences

- **Zero live-key dependency in PR CI**: Integration and leakage suites exercise the full FastAPI, Vault, and provider-adapter stack deterministically.
- **Production safety**: Misconfigured production deployments fail fast on boot with exit code `2` before serving traffic.
- **Simplicity**: Generating the dummy PNG with standard-library `zlib` and `struct` avoids adding a runtime imaging dependency (`Pillow`) solely for test doubles.

## Alternatives Considered

- **Mocking at the HTTP layer (`respx`) inside integration/E2E servers**: Rejected for full-process integration and web E2E runs because external ASGI/worker processes need an explicit, runtime-configurable adapter without patching `httpx` globals in production builds.
