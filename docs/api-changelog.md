# API Changelog

All notable changes to the Marketly El Posts v1 API contract (`packages/api-client/openapi.json`) are recorded here.

See [API Conventions](api/conventions.md) and [v1 Endpoint Catalog](api/endpoint-catalog.md) for the canonical v1 contract reference.

## Entry Format

Each release or contract change adds a date section (`## YYYY-MM-DD`) with bullets categorized by kind (`added`, `changed`, `breaking`, `deprecated`, or `removed`), naming the affected operations (`METHOD /api/v1/...`). Entries marked `breaking` must state what clients must change.

CI enforces that any pull request modifying `packages/api-client/openapi.json` also updates this file.

## 2026-12-12

- **added**: v1 contract frozen — published typed stubs for the 22 new operations alongside `GET /api/v1/health`:
  - `GET /api/v1/health/ready`
  - `GET /api/v1/me`
  - `GET /api/v1/credentials`
  - `PUT /api/v1/credentials/{provider}`
  - `POST /api/v1/credentials/{provider}/verify`
  - `DELETE /api/v1/credentials/{provider}`
  - `GET /api/v1/models`
  - `GET /api/v1/brand-kits`
  - `POST /api/v1/brand-kits`
  - `GET /api/v1/brand-kits/{brand_kit_id}`
  - `PATCH /api/v1/brand-kits/{brand_kit_id}`
  - `DELETE /api/v1/brand-kits/{brand_kit_id}`
  - `PUT /api/v1/brand-kits/{brand_kit_id}/logos/{logo_kind}`
  - `DELETE /api/v1/brand-kits/{brand_kit_id}/logos/{logo_kind}`
  - `POST /api/v1/generations`
  - `GET /api/v1/generations/{generation_id}`
  - `POST /api/v1/generations/{generation_id}/cancel`
  - `GET /api/v1/content`
  - `GET /api/v1/content/{content_id}`
  - `PATCH /api/v1/content/{content_id}`
  - `DELETE /api/v1/content/{content_id}`
  - `POST /api/v1/content/{content_id}/regenerate`
- **added**: `400 request.malformed` is now declared on `POST /api/v1/brand-kits`, `PATCH /api/v1/brand-kits/{brand_kit_id}`, `PUT /api/v1/brand-kits/{brand_kit_id}/logos/{logo_kind}`, `PATCH /api/v1/content/{content_id}`, `POST /api/v1/content/{content_id}/regenerate`, `PUT /api/v1/credentials/{provider}` and `POST /api/v1/generations`.
- **added**: `500 internal.error` (`ErrorEnvelope`) is now declared on every operation.
- **changed**: wrong body types and unparseable form/multipart bodies now return `400 request.malformed` (previously `http.400` for form bodies); rejected CORS preflights now return the `ErrorEnvelope`.
- **changed**: `ContentPatch.revert_caption` is optional in the generated client types (it already defaulted to `false`).
- **added**: `putBrandKitLogo` helper in `@marketly/api-client` for multipart logo upload; `createApiClient` now requires an https `baseUrl` (http only for loopback hosts).
- **added**: `HTTPBearer` security scheme is now declared on the 21 protected `/api/v1` operations (only `GET /api/v1/health` and `GET /api/v1/health/ready` remain public).
- **changed**: `GET /api/v1/me` is now implemented (returns `MeOut` from verified JWT claims) and its `501` stub response is removed.
- **changed**: credentials operations implemented (`GET /api/v1/credentials`, `PUT /api/v1/credentials/{provider}`, `POST /api/v1/credentials/{provider}/verify`, `DELETE /api/v1/credentials/{provider}`) and their `501` stub responses removed (all declared `404` ownership responses remain).

## 2026-12-13

- **changed**: `GET /api/v1/models` is now implemented — removes the `501` stub response, preserves the frozen `ModelsOut` response shape, adds `Cache-Control: private, max-age=300`, and declares `422` alongside `401` (with `model.unknown`, `model.disabled`, and `model.provider_mismatch` added to the shared error code catalog for selection validation).
- **changed**: Brand Kit CRUD endpoints implemented (`GET /api/v1/brand-kits`, `POST /api/v1/brand-kits`, `GET /api/v1/brand-kits/{brand_kit_id}`, `PATCH /api/v1/brand-kits/{brand_kit_id}`, `DELETE /api/v1/brand-kits/{brand_kit_id}`) and their `501` stub responses removed (all declared `404` ownership responses remain; `brand_kit.not_found`, `brand_kit.limit_reached`, and `brand_kit.name_taken` added to the shared error code catalog).
- **changed**: Brand Kit logo asset endpoints implemented (`PUT /api/v1/brand-kits/{brand_kit_id}/logos/{logo_kind}`, `DELETE /api/v1/brand-kits/{brand_kit_id}/logos/{logo_kind}`) and their `501` stub responses removed; `BrandKitOut.logos` now returns signed `LogoOut` entries (600s TTL) ordered `primary`, `light`, `icon`, and `asset.too_large`, `asset.unsupported_type`, and `asset.not_found` are added to the shared error code catalog.
- **changed**: Post generation and content detail endpoints implemented (`POST /api/v1/generations`, `GET /api/v1/generations/{generation_id}`, `POST /api/v1/generations/{generation_id}/cancel`, `GET /api/v1/content/{content_id}`) and their `501` stub responses removed; `generation.not_cancelable` and `generation.terminal` are added to the shared error code catalog (`010-post-generation`).

## 2026-12-14

- **changed**: `POST /api/v1/generations` accepts `logo_overlay` (`{"logo": "primary" | "light" | "icon", "position": "top_left" | "top_right" | "bottom_left" | "bottom_right"}`) on `caption_and_image` requests (feature 011). An overlay on a caption-only request is refused with `422 validation.failed`, `details.fields.logo_overlay = "requires_image"`, replacing 010's `not_supported_yet`.
- **added**: error code `brand_kit.logo_missing` (`422` from `POST /api/v1/generations` when the kit has no logo of the chosen kind, `details = {"logo": "<kind>"}`). The same code is the stored job error of a `partially_succeeded` generation whose logo was removed or replaced after submit; the caption is saved and no image is requested.
- **added**: `ContentItemOut.logo_overlay` on `GET /api/v1/content/{content_id}`: the overlay used for the image, or `null`. Additive and optional.
- **changed**: generated images are now exactly the platform size (Instagram 1080 × 1350, Facebook 1080 × 1080, LinkedIn 1200 × 627), so `image_width` and `image_height` on content items always equal those values when an image exists. No schema change.
- **changed**: `POST /api/v1/generations` now enforces idempotency (`Idempotency-Key` persisted for 24 hours; replays return `202` with `Idempotent-Replayed: true`, exposed in CORS `expose_headers`; reusing a key with a different body returns `409 idempotency.key_reused`) and atomic per-user rate limits (`429 rate_limited.per_minute` above 10 starts in 60 s and `429 rate_limited.concurrent` above 3 active jobs, both with `Retry-After` and `details.retry_after_s`).
- **added**: error code `generation.interrupted` stored on `generations.error` (returned by `GET /api/v1/generations/{generation_id}`) when the `pg_cron` sweeper marks an orphaned `queued`/`running` generation as `failed` after 5 minutes.

## 2026-12-15

- **changed**: Content Library endpoints implemented (`GET /api/v1/content`, `PATCH /api/v1/content/{content_id}`, `DELETE /api/v1/content/{content_id}`) and their `501` stub responses removed (feature 013).
- **changed**: `GET /api/v1/content/{content_id}` `download_url` now signs downloads as `marketly-<platform>-<YYYY-MM-DD>.png` (UTC date of `created_at`) instead of `<platform>-<YYYYmmdd-HHMM>.png`.
- **changed**: `PATCH /api/v1/content/{content_id}` (`ContentPatch`) enforces exactly one action per request (`caption`, `revert_caption: true`, or `is_favorite`), trims captions, and validates them against platform character limits (`422 validation.failed`). The schema also caps `caption` at 63,206 characters (`maxLength`, the largest platform limit), so oversized bodies are refused before any lookup; `GET /api/v1/content` enforces `created_from < created_to` (`422 validation.failed`).

## 2026-12-20

- **changed**: `POST /api/v1/content/{content_id}/regenerate` is now implemented (feature 014) and its `501` stub response is removed. It follows feature 012's check order with hash scope `content.regenerate.v1:<content_id>`, copies brief, goal, call to action, hashtags, and platform from the source generation, validates scope-specific fields (`caption` requires null `image_model` and `logo_overlay`; `image`/`both` require `image_model`), admits through `start_generation`, and returns `202` with `Location` (plus `Idempotent-Replayed: true` on replays).
- **added**: `ContentItemOut.regeneration` (`RegenerationDefaults`: `brand_kit_id` null when the kit was deleted, `brand_kit_name`, `provider`, `text_model`, `image_model`, `logo_overlay`, `image_retry_available`) on `GET /api/v1/content/{content_id}`.
- **added**: `ContentVersion.source_content_id` (`uuid | null`) on `GET /api/v1/content/{content_id}`; `versions` now returns every item in the post's `version_group_id` ordered by `(created_at, id)`.
- **added**: stored job error code `content.source_deleted` (`generations.error` returned by `GET /api/v1/generations/{generation_id}`) when a regeneration's source post is deleted before or during the run ("The original post was deleted while this version was being made.").

## 2026-12-25

- **changed**: a caption-only regeneration keeps the `image_model` of the image it reuses, and `GET /api/v1/content/{content_id}` reports that image's `logo_overlay` (also in `regeneration`), instead of `null` for both.
- **changed**: `POST /api/v1/content/{content_id}/regenerate` with `scope: "image"` saves the source's caption as it is when the image is ready, so edits made meanwhile are kept.
- **changed**: `POST /api/v1/content/{content_id}/regenerate` returns `404 content.not_found`, instead of `500`, when the source is deleted while the request is being admitted.
- **changed**: `PATCH /api/v1/content/{content_id}` counts the caption plus its hashtags, in UTF-16 units, against the platform limit, as generation does. An edit that fits only without its hashtags now returns `422 validation.failed` with `details.fields.caption`.
- **changed**: a blank caption in `PATCH /api/v1/content/{content_id}` is reported under `details.fields.caption` instead of `details.fields.body`.
- **changed**: `PATCH /api/v1/content/{content_id}` returns `200` with `image_url` and `download_url` set to `null` when the change is saved but the image links can't be signed, instead of `500`.

## 2027-01-02

- **added**: `PUT /api/v1/credentials/{provider}` and `POST /api/v1/credentials/{provider}/verify` return `429 rate_limited.per_minute` with `Retry-After` and `details.retry_after_s` after 10 key checks in a minute (both operations count together).
- **added**: `POST /api/v1/generations` and `POST /api/v1/content/{content_id}/regenerate` return `409 storage.limit_reached` when an image is requested and the user already stores 1 GB of images.
- **changed**: every request body is limited to 512 KB (`413 request.too_large`), checked before sign-in. Logo uploads keep their 6 MB limit (`413 asset.too_large`).
- **changed**: `/api/v1/docs` and `/api/v1/openapi.json` are served in development only (previously also staging).
