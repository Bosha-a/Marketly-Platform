# Marketly - ماركتلي 

BYOK (Bring Your Own Key) social media content generation workspace built with Next.js 15, FastAPI, and Supabase.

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
