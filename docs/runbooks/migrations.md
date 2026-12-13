# Runbook: Database Migrations and Schema Safety

All schema, grant, and RLS policy changes in Marketly El Posts follow strict forward-only migration rules (`FR-010`, `FR-011`, `FR-012`).

## Core Rules

1. **Migrations only — never edit schemas in the Supabase Dashboard**:
   - Every database change MUST be delivered as a new SQL file under `supabase/migrations/` and applied via `supabase db push` (staging/production) or `supabase db reset` (local).
   - Manual schema edits in staging or production dashboards are strictly forbidden.
2. **Immutable history**:
   - Once a migration file is merged to `main`, it MUST NEVER be modified, renamed, or deleted.
3. **Naming and chronological order**:
   - Every migration filename MUST match `^\d{14}_[a-z0-9_]+\.sql$` and sort strictly after the newest migration already on the base branch.
4. **Expand, then contract**:
   - Migrations MUST remain forward-only and compatible with the currently running release.
   - Destructive operations (`DROP TABLE`, `DROP COLUMN`, `ALTER COLUMN ... TYPE`, `RENAME`, `TRUNCATE`) MUST NOT appear in the same release that removes code references. They may only run in a subsequent release and MUST include a `-- contract: <reason>` comment line naming the release that stopped using the object.
5. **Policy tests travel with schema changes**:
   - Any PR that adds or alters a table or policy in `public` or `storage` (`CREATE TABLE`, `ALTER TABLE`, `CREATE POLICY`, `ALTER POLICY`, including unqualified table names, which land in `public`) MUST also add or update pgTAP tests under `supabase/tests/`.
6. **No RLS bypass or anonymous exposure**:
   - Migrations MUST NOT contain `BYPASSRLS`, `DISABLE ROW LEVEL SECURITY`, policies targeting `anon`, `USING (true)` or `WITH CHECK (true)` on user tables, or `GRANT ... TO anon` / `GRANT ... TO public` (PUBLIC includes `anon`).
7. **Functions in `public` are not callable by default; `private` needs `USAGE` for `service_role`**:
   - PostgREST exposes every `public` function at `/rest/v1/rpc/<name>`, and PostgreSQL lets PUBLIC execute new functions. Each new function in `public` MUST `revoke execute on function … from public, anon, authenticated;`, then `grant execute … to authenticated` only if signed-in users should call it.
   - `supabase/tests/014_grants_and_policies.test.sql` fails while any `public` function is executable by `anon` or `authenticated`, so a function meant for users also needs that test's allowlist updated in the same PR.
   - Schema `private` has no `USAGE` grant for `service_role` by default: migrations adding privileged functions there must ensure `grant usage on schema private to service_role;` and explicitly `revoke all … from public, anon, authenticated; grant execute … to service_role;`.

## Local Workflow

With Docker Desktop running and Node 24 on `PATH`:

```powershell
# Reset local database from scratch, apply all migrations, and load seed.sql
pnpm dev:reset-db
# or directly:
pnpm exec supabase db reset

# Run all pgTAP tests under supabase/tests/
pnpm exec supabase test db

# Run RLS, grant, and migration-rule CI checks locally
uv run --project scripts/ci python scripts/ci/check_rls.py
uv run --project scripts/ci python scripts/ci/check_migrations.py --base origin/main
```

## Schema Drift Detection

In the staging and production deployment pipeline (feature `016`), `supabase db diff --linked` runs before release and **fails if any diff is non-empty**, catching out-of-band dashboard edits immediately (`FR-010`).

## Brand Kit rules (feature 008)

`20261212002000_brand_kit_rules.sql` adds the Brand Kit checks `NOT VALID`: they apply to every
new or updated row at once, without scanning the table under an exclusive lock.
`20261212002100_validate_brand_kit_rules.sql` then validates them in its own transaction, under a
lock that doesn't block reads or writes.

Legacy rows that break a rule can only exist from direct PostgREST writes, because the API
returned 501 until feature 008. Before deploying, find them:

```sql
select id, user_id, name from public.brand_kits
where not (char_length(name) between 1 and 60 and name = btrim(name))
   or jsonb_typeof(colors) <> 'array'
   or jsonb_array_length(colors) not between 1 and 10
   or jsonb_array_length(jsonb_path_query_array(colors, '$[*] ? (@.role == "primary")')) <> 1;
```

The colour and font shape checks are listed in the migration; if the validate migration fails on
one of them, its error names the constraint. For each row found:

1. **Untrimmed name:** set `name = btrim(name)`, unless that collides with another of the user's
   kits; then append ` (2)`.
2. **Bad colours or fonts:** there is no safe automatic fix. Contact the owner, or delete the kit
   if it was a test row. Past generations keep their `brand_kit_snapshot`.

If the validate migration fails, it changes no data and the constraints stay `NOT VALID` (still
enforced for new rows). Repair the rows, then re-run it.
