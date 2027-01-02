# Marketly - ماركتلي 

Marketly writes captions and creates images for Facebook, Instagram and LinkedIn posts, using your own Google Gemini or OpenAI API key. You save your brand's colors, fonts and logos once, describe the post you want, and get a caption and an image sized for the platform you picked.

It is a multi-tenant web app built with Next.js 15, FastAPI and Supabase. Because it is BYOK (Bring Your Own Key), the AI provider bills you directly for what you generate.

## Features

- **Bring your own key**: Connect a Gemini or OpenAI key. Keys are verified with the provider and stored in Supabase Vault.
- **Choice of model**: Pick the text and image model for each post.
- **Brand Kits**: Save colors, fonts and up to three logo variants (primary, light and icon) for each brand.
- **Post generation**: Write a brief, choose a goal and an optional call to action, then generate a caption alone or a caption with an image.
- **Platform sizing**: Images are fitted to the chosen platform, and your logo can be placed in any corner.
- **Content library**: Search, filter, favorite and edit saved posts, or regenerate one as a new version.
- **Private data**: The API checks ownership on every request, and Postgres row-level security enforces it again in the database.

| Platform | Image size | Caption limit |
| --- | --- | --- |
| Instagram | 1080 × 1350 | 2,200 characters |
| Facebook | 1080 × 1080 | 63,206 characters |
| LinkedIn | 1200 × 627 | 3,000 characters |

## How It Works

1. Create an account and add your Gemini or OpenAI key.
2. Create a Brand Kit.
3. Choose a platform and model, write a brief, and generate the post.
4. Edit the caption, copy it, or regenerate the post from your library.

## Tech Stack

| Part | Technology |
| --- | --- |
| Web | Next.js 15, React 19, TypeScript, Tailwind CSS 4, TanStack Query |
| API | Python 3.12, FastAPI, Pydantic, Pillow |
| Data and sign-in | Supabase (Postgres, Auth, Storage, Vault) |
| Tests | Vitest, Playwright, axe, pytest, pgTAP |

## Repository Layout

- `apps/web`: Next.js 15.5.x (App Router, TypeScript strict) web application
- `apps/api`: Python 3.12 / FastAPI service managed with `uv`
- `packages/api-client`: Generated TypeScript API schema types (`@marketly/api-client`)
- `supabase`: Local Supabase config, migrations, pgTAP tests, and local-only `seed.sql`
- `scripts/dev`: Windows PowerShell developer scripts (`check-prereqs`, `setup`, `start`, `stop`, `reset-db`)
- `scripts/ci`: Cross-platform Python CI and governance scripts (`uv run --project scripts/ci`)
- `docs`: Architecture Decision Records (`docs/adr/`), API contract conventions (`docs/api/`), runbooks (`docs/runbooks/`), and Constitution pointer (`docs/constitution.md`)

## Local Development (Windows Only)

Local development supports **Windows 11 with PowerShell** and **Docker Desktop**.

### 1. Install Prerequisites

Install required tools using `winget` in PowerShell:

```powershell
winget install Git.Git
winget install Docker.DockerDesktop
winget install OpenJS.NodeJS.LTS
winget install astral-sh.uv
```

Enable Corepack for `pnpm` 9 and install Python 3.12 via `uv`:

```powershell
corepack enable
corepack prepare pnpm@9.15.9 --activate
uv python install 3.12
```

Start **Docker Desktop** and verify all prerequisites:

```powershell
pnpm dev:check
```

### 2. Setup, Start, and Sign In

```powershell
pnpm dev:setup
pnpm dev:start
```

Once started, open:

- **Web app**: http://localhost:3000 (sign in at `/sign-in`)
- **API docs**: http://localhost:8000/api/v1/docs
- **Supabase Studio**: http://127.0.0.1:54323
- **Local mail viewer**: http://127.0.0.1:54324

Local seed account (local development only, created by `supabase/seed.sql`):

- **Email**: `dev@marketly.local`
- **Password**: `devpassword1`

### 3. Developer Commands

| Command | Purpose |
| --- | --- |
| `pnpm dev:check` | Verify Git, Docker Desktop, Node 24.x, pnpm 9, uv, and Python 3.12 |
| `pnpm dev:setup` | Install frozen dependencies, create `.env` files, and populate local Supabase keys |
| `pnpm dev:start` | Start local Supabase, API (`:8000`), and web (`:3000`) |
| `pnpm dev:reset-db` | Reset local database, apply migrations, and load `seed.sql` |
| `pnpm --filter web e2e` | Check accessibility, keyboard use and screen sizes in a real browser (see below) |
| `pnpm dev:stop` | Stop local API, web, and Supabase containers |

### 4. Browser Checks

Install the test browser once with `pnpm --filter web exec playwright install chromium`, then run
`pnpm --filter web e2e`. They need local Supabase and an API started with `FAKE_PROVIDERS=true`.

- An API or web app that is already running is reused. Otherwise the tests start both, and the web
  app needs `pnpm --filter web build` first.
- The tests create their own users and delete them afterwards. They refuse to run against a Supabase
  that isn't on this computer.

## Troubleshooting

- **Docker Desktop not running**: Start Docker Desktop and wait until the engine reports healthy before running `pnpm dev:setup` or `pnpm dev:start`.
- **`pnpm` version mismatch**: Run `corepack enable` and `corepack prepare pnpm@9.15.9 --activate` in an elevated or regular PowerShell session.
- **Missing or invalid configuration**:
  - API validation: `uv run --directory apps/api python -m app --check-config`
  - Web public-env guard: `pnpm --filter web check:env`
- **Database schema or seed out of sync**: Run `pnpm dev:reset-db`.

## Governance & Security

- See [API Conventions](docs/api/conventions.md), [v1 Endpoint Catalog](docs/api/endpoint-catalog.md), and [API Changelog](docs/api-changelog.md) for the frozen v1 API contract.
- See [CONTRIBUTING.md](CONTRIBUTING.md) for the pull request flow (`ci-ok`, `ai-review`, `owner-signoff`) and ADR rules.
- See [SECURITY.md](SECURITY.md) to report security vulnerabilities privately.

## License

Licensed under the [Apache License 2.0](LICENSE).
