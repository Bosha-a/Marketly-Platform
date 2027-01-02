# Contract: v1 Endpoint Catalog (FR-014)

Every operation below is published in `packages/api-client/openapi.json` by this feature as a
typed stub (501 `not_implemented`), except `GET /health`, which feature 001 already implements.
The owning feature replaces the stub body and fills in the schema details; it must not change the
method, path or schema **name** without a changelog entry.

Prefix every path with `/api/v1`. All shapes follow [conventions.md](./conventions.md). Schema
names are fixed by implementation plan Task 8; field-level rules belong to the owning feature.

| # | Method | Path | Request | Success response | Declared errors | Owner |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | GET | `/health` | — | 200 `HealthResponse` | — | 001 (done) |
| 2 | GET | `/health/ready` | — | 200 `ReadinessOut` | 503 | 017 / plan Task 10 |
| 3 | GET | `/me` | — | 200 `MeOut` | 401 | 003 |
| 4 | GET | `/credentials` | — | 200 `CredentialsOut` (one `CredentialStatus` per provider) | 401 | 005 |
| 5 | PUT | `/credentials/{provider}` | `CredentialPut` | 200 `CredentialStatus` | 401, 404, 422, 429, 502 | 005 |
| 6 | POST | `/credentials/{provider}/verify` | — | 200 `CredentialStatus` | 401, 404, 409, 429, 502 | 005 |
| 7 | DELETE | `/credentials/{provider}` | — | 204 | 401, 404 | 005 |
| 8 | GET | `/models` | — | 200 `ModelsOut` | 401 | 007 |
| 9 | GET | `/brand-kits` | `PageParams` | 200 `Page[BrandKitOut]` | 400, 401, 422 | 008 |
| 10 | POST | `/brand-kits` | `BrandKitCreate` | 201 `BrandKitOut` | 401, 409, 422 | 008 |
| 11 | GET | `/brand-kits/{brand_kit_id}` | — | 200 `BrandKitOut` | 401, 404 | 008 |
| 12 | PATCH | `/brand-kits/{brand_kit_id}` | `BrandKitUpdate` | 200 `BrandKitOut` | 401, 404, 409, 422 | 008 |
| 13 | DELETE | `/brand-kits/{brand_kit_id}` | — | 204 | 401, 404 | 008 |
| 14 | PUT | `/brand-kits/{brand_kit_id}/logos/{logo_kind}` | multipart `file` | 200 `LogoOut` | 401, 404, 413, 415, 422 | 009 |
| 15 | DELETE | `/brand-kits/{brand_kit_id}/logos/{logo_kind}` | — | 204 | 401, 404 | 009 |
| 16 | POST | `/generations` | `GenerationCreate` + `Idempotency-Key` | 202 `GenerationOut` | 401, 404, 409, 422, 429 | 010, 012 |
| 17 | GET | `/generations/{generation_id}` | — | 200 `GenerationOut` | 401, 404 | 010 |
| 18 | POST | `/generations/{generation_id}/cancel` | — | 200 `GenerationOut` | 401, 404, 409 | 010 |
| 19 | GET | `/content` | `PageParams` + `ContentFilters` | 200 `Page[ContentListItem]` | 400, 401, 422 | 013 |
| 20 | GET | `/content/{content_id}` | — | 200 `ContentItemOut` | 401, 404 | 013 |
| 21 | PATCH | `/content/{content_id}` | `ContentPatch` | 200 `ContentItemOut` | 401, 404, 422 | 013 |
| 22 | DELETE | `/content/{content_id}` | — | 204 | 401, 404 | 013 |
| 23 | POST | `/content/{content_id}/regenerate` | `RegenerateRequest` + `Idempotency-Key` | 202 `GenerationOut` | 401, 404, 409, 422, 429 | 014, 012 (done) |

Every operation also implicitly declares 500 `internal.error`. Stubs additionally declare 501
until implemented. The 413 and 415 behavior of row 14 (size and file-type checks) is raised by
feature 009; this feature only declares the statuses.

## Path parameter types

| Parameter | Type |
| --- | --- |
| `provider` | `Provider` enum: `gemini`, `openai` |
| (query/body) `platform` | `Platform` enum: `facebook`, `instagram`, `linkedin` |
| `logo_kind` | `LogoKind` enum: `primary`, `light`, `icon` (feature 009, FR-001) |
| `brand_kit_id`, `generation_id`, `content_id` | UUID |

An invalid enum or UUID in a path → 422 `validation.failed` naming the parameter.

## Query parameters of `GET /content` (`ContentFilters`, feature 013 FR-002)

`platform` (`facebook` \| `instagram` \| `linkedin`), `brand_kit_id` (UUID), `favorite` (bool),
`created_from` / `created_to` (date-time, UTC), `q` (string, 2–200 characters, case-insensitive
caption search). Filters combine with AND. Their filtering behavior ships with feature 013; this
feature publishes the parameters.

## Stub schemas published now

The stub schemas carry the fields fixed by implementation plan Task 8, typed per
[../data-model.md](../data-model.md) conventions (UUID `id`/`*_id`, `UtcDateTime` `*_at`).
Feature-specific validators (lengths, patterns, enums beyond those above) are added by the owner.
Three additions to Task 8's list are fixed here:

- `CredentialsOut{items: list[CredentialStatus]}`, for row 4.
- `ReadinessOut{status: Literal["ready"], checks: dict[str, Literal["ok"]]}`, for row 2.
- `CredentialStatus.last_error_code: str | None`, which plan Task 19 adds; published now so
  feature 005 does not change the frozen shape.

## Fully specified schemas

Implementation plan Task 8 leaves these two by reference, so their fields are fixed here.
Owning features add validators but must not add, remove or rename fields without a changelog entry.

**`GenerationCreate`** (sources: spec 010 FR-001, FR-002 and Key Entities; spec 011 for the overlay)

| Field | Type | Notes |
| --- | --- | --- |
| `brand_kit_id` | UUID | Required, no default (GEN-R1) |
| `platform` | `Platform` | Required, no default |
| `provider` | `Provider` | Required, no default |
| `text_model` | string | Required, no default |
| `image_model` | string or null | Required when `output` is `caption_and_image`, otherwise null |
| `brief` | string | Required, 10–2,000 characters |
| `goal` | `awareness` \| `promotion` \| `engagement` \| `announcement` | Required |
| `call_to_action` | string or null | Optional, up to 120 characters |
| `include_hashtags` | boolean | Required |
| `output` | `caption` \| `caption_and_image` | Required |
| `logo_overlay` | `LogoOverlay` or null | Optional; only with `caption_and_image` |

**`ContentItemOut`** (sources: spec 013 Key Entities and FR-003/FR-004/FR-006; spec 014 version link)

| Field | Type | Notes |
| --- | --- | --- |
| `id` | UUID | |
| `generation_id` | UUID | |
| `source_content_id` | UUID or null | The item it was regenerated from |
| `platform` | `Platform` | |
| `caption` | string | Current, possibly edited |
| `original_caption` | string | As generated; restorable |
| `hashtags` | list of string | |
| `image_url` | string or null | Signed, short-lived |
| `download_url` | string or null | Signed, short-lived, full resolution |
| `image_width`, `image_height` | integer or null | |
| `provider` | `Provider` | |
| `text_model` | string | |
| `image_model` | string or null | |
| `brand_kit_snapshot` | `BrandKitSnapshot{id: UUID, name: str, colors: list[ColorEntry], fonts: Fonts, logo_kinds: list[LogoKind]}` | Never includes storage paths |
| `is_favorite` | boolean | |
| `versions` | list of `ContentVersion{id: UUID, created_at, source_content_id: UUID \| null}` | Full version chain ordered by `(created_at, id)` (014) |
| `regeneration` | `RegenerationDefaults` | Pre-filled choices and `image_retry_available` (014) |
| `created_at`, `updated_at` | `UtcDateTime` | |
